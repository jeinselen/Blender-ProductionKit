import bpy
import math
import os
import tempfile
from mathutils import Euler, Vector

# Renders the active object with the current scene's render engine and settings,
# then stores the result as the preview of the selected (local) asset.
# This mirrors the built-in "Render Active Object" operator (ed.lib_id_generate_preview_from_object):
# square image, 85mm lens, camera placed relative to the object's own orientation, framed to fit
# the object, transparent background. The built-in version uses Workbench instead of the scene engine.

PREVIEW_SIZE = 256 # Matches the built-in large asset preview size
PREVIEW_LENS = 85.0 # Matches the built-in preview camera
PREVIEW_MARGIN = 1.1 # Extra camera distance beyond the exact fit, so edges aren't clipped
PREVIEW_ANGLE = Euler((math.pi * 0.4, 0.0, math.pi * 0.1)) # Matches the built-in preview camera rotation

GEOMETRY_TYPES = {'MESH', 'CURVE', 'SURFACE', 'META', 'FONT', 'CURVES', 'POINTCLOUD', 'VOLUME', 'GREASEPENCIL'}
KEEP_VISIBLE_TYPES = {'LIGHT', 'LIGHT_PROBE'}



# Returns the active asset's local ID, if it belongs to the current file
def get_local_asset_id(context):
	asset = getattr(context, "asset", None)
	if asset is None:
		return None
	return asset.local_id



# Collections from the scene root down to (and including) any that contain the object
def collections_containing(scene, obj):
	found = []
	def search(collection, path):
		path = path + [collection]
		if obj.name in collection.objects:
			for item in path:
				if item not in found:
					found.append(item)
		for child in collection.children:
			search(child, path)
	search(scene.collection, [])
	return found



class PRODUCTIONKIT_OT_asset_render_preview(bpy.types.Operator):
	"""Render the active object with the scene's render engine and settings, and use the image as the selected asset's preview"""
	bl_idname = "productionkit.asset_render_preview"
	bl_label = "Render Active Object (Scene Engine)"
	bl_description = "Render the active object using the current scene's render engine and settings, and store it as the selected asset's preview"
	bl_options = {'REGISTER', 'INTERNAL'}
	
	@classmethod
	def poll(cls, context):
		obj = context.active_object
		if obj is None or obj.type not in GEOMETRY_TYPES:
			return False
		return get_local_asset_id(context) is not None
	
	def execute(self, context):
		target = get_local_asset_id(context)
		obj = context.active_object
		scene = context.scene
		
		if target is None:
			self.report({'ERROR'}, "Select an asset from the current file")
			return {'CANCELLED'}
		
		try:
			pixels = render_object_preview(context, scene, obj)
		except Exception as error:
			self.report({'ERROR'}, f"Preview render failed: {error}")
			return {'CANCELLED'}
		
		# Store the image as the asset preview
		target.preview_ensure()
		preview = target.preview
		preview.image_size = (PREVIEW_SIZE, PREVIEW_SIZE)
		preview.image_pixels_float.foreach_set(pixels)
		
		# Refresh the Asset Browser thumbnails
		for window in context.window_manager.windows:
			for area in window.screen.areas:
				area.tag_redraw()
		
		return {'FINISHED'}



def render_object_preview(context, scene, obj):
	"""Returns a flat RGBA float list (display-referred, bottom-up) rendered from the object"""
	import numpy as np
	
	view_layer = context.view_layer
	render = scene.render
	
	# Remember everything that gets changed so it can be restored
	saved_camera = scene.camera
	saved_render = {
		'resolution_x': render.resolution_x,
		'resolution_y': render.resolution_y,
		'resolution_percentage': render.resolution_percentage,
		'pixel_aspect_x': render.pixel_aspect_x,
		'pixel_aspect_y': render.pixel_aspect_y,
		'film_transparent': render.film_transparent,
		'use_border': render.use_border,
		'use_sequencer': render.use_sequencer,
	}
	saved_hide_render = {item: item.hide_render for item in scene.objects}
	saved_selection = {item: item.select_get(view_layer=view_layer) for item in view_layer.objects}
	saved_active = view_layer.objects.active
	saved_collections = {}
	for collection in collections_containing(scene, obj):
		if collection != scene.collection:
			saved_collections[collection] = collection.hide_render
	
	camera_data = None
	camera_object = None
	image = None
	render_path = os.path.join(tempfile.gettempdir(), "productionkit_asset_preview.png")
	
	try:
		# Hide everything except the active object and lights
		for item in scene.objects:
			if item == obj:
				item.hide_render = False
			elif item.type not in KEEP_VISIBLE_TYPES:
				item.hide_render = True
		for collection in saved_collections:
			collection.hide_render = False
		
		# Temporary camera, placed like the built-in preview camera
		camera_data = bpy.data.cameras.new("ProductionKit Preview Camera")
		camera_data.lens = PREVIEW_LENS
		camera_data.sensor_fit = 'AUTO'
		camera_object = bpy.data.objects.new("ProductionKit Preview Camera", camera_data)
		scene.collection.objects.link(camera_object)
		
		camera_object.rotation_mode = 'QUATERNION'
		camera_object.location = obj.matrix_world.translation
		camera_object.rotation_quaternion = obj.matrix_world.to_quaternion() @ PREVIEW_ANGLE.to_quaternion()
		scene.camera = camera_object
		
		# Square output, transparent background
		render.resolution_x = PREVIEW_SIZE
		render.resolution_y = PREVIEW_SIZE
		render.resolution_percentage = 100
		render.pixel_aspect_x = 1.0
		render.pixel_aspect_y = 1.0
		render.film_transparent = True
		render.use_border = False
		render.use_sequencer = False
		
		# Frame the active object only
		for item in view_layer.objects:
			item.select_set(item == obj, view_layer=view_layer)
		view_layer.objects.active = obj
		view_layer.update()
		bpy.ops.view3d.camera_to_view_selected()
		view_layer.update()
		
		# The fit is exact, which clips the edges once the render filter and antialiasing are applied
		# Pull the camera straight back from the middle of the object bounds to leave a small margin
		depsgraph = context.evaluated_depsgraph_get()
		bounds = [obj.matrix_world @ Vector(corner) for corner in obj.evaluated_get(depsgraph).bound_box]
		center = sum(bounds, Vector()) / len(bounds)
		camera_object.location = center + (camera_object.location - center) * PREVIEW_MARGIN
		view_layer.update()
		
		# Fit the clipping range around the object
		matrix = camera_object.matrix_world.inverted() @ obj.matrix_world
		depths = [-(matrix @ Vector(corner)).z for corner in obj.evaluated_get(depsgraph).bound_box]
		camera_data.clip_start = max(min(depths) * 0.5, max(depths) * 0.0001, 0.00001)
		camera_data.clip_end = max(max(depths) * 4.0, camera_data.clip_start * 10.0)
		
		# Render using the scene's engine
		bpy.ops.render.render()
		
		# Grab the colour managed result
		render_result = bpy.data.images.get("Render Result")
		if render_result is None:
			raise RuntimeError("no render result")
		render_result.save_render(render_path, scene=scene)
		image = bpy.data.images.load(render_path)
		image.colorspace_settings.name = 'sRGB'
		if tuple(image.size) != (PREVIEW_SIZE, PREVIEW_SIZE):
			raise RuntimeError(f"unexpected render size {tuple(image.size)}")
		pixels = np.empty(PREVIEW_SIZE * PREVIEW_SIZE * 4, dtype=np.float32)
		image.pixels.foreach_get(pixels)
		return pixels
	
	finally:
		# Clean up and restore the scene
		if image is not None:
			bpy.data.images.remove(image)
		if os.path.exists(render_path):
			os.remove(render_path)
		scene.camera = saved_camera
		if camera_object is not None:
			bpy.data.objects.remove(camera_object)
		if camera_data is not None:
			bpy.data.cameras.remove(camera_data)
		for key, value in saved_render.items():
			setattr(render, key, value)
		for item, value in saved_hide_render.items():
			item.hide_render = value
		for collection, value in saved_collections.items():
			collection.hide_render = value
		for item, value in saved_selection.items():
			item.select_set(value, view_layer=view_layer)
		view_layer.objects.active = saved_active



# Placed above the built-in "Render Active Object" entry in the preview dropdown
def draw_preview_menu(self, context):
	self.layout.operator(PRODUCTIONKIT_OT_asset_render_preview.bl_idname, text="Render Active Object (Scene Engine)")



classes = (
	PRODUCTIONKIT_OT_asset_render_preview,
)

def register():
	for cls in classes:
		bpy.utils.register_class(cls)
	bpy.types.ASSETBROWSER_MT_metadata_preview_menu.prepend(draw_preview_menu)

def unregister():
	bpy.types.ASSETBROWSER_MT_metadata_preview_menu.remove(draw_preview_menu)
	for cls in reversed(classes):
		bpy.utils.unregister_class(cls)
