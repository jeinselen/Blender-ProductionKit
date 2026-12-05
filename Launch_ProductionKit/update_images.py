import bpy

from . import utility_panel

###########################################################################
# Native enum helpers

# Blender only keeps the strings of dynamic enum items alive while Python holds a reference
_enum_items = {}

def _native_colorspaces():
	return bpy.types.ColorManagedInputColorspaceSettings.bl_rna.properties['name'].enum_items

def _native_alpha_modes():
	return bpy.types.Image.bl_rna.properties['alpha_mode'].enum_items

def native_enum(source, storage, missing_description):
	"""EnumProperty callbacks listing the items of a native enum, storing the chosen identifier in the `storage` string property"""
	def items(self, context):
		options = [(item.identifier, item.name, item.description, 'NONE') for item in source()]
		stored = getattr(self, storage)
		missing = stored if stored and stored not in (option[0] for option in options) else None
		if missing:
			options.append((missing, f"{missing} (missing)", missing_description, 'ERROR'))
		key = (storage, missing)
		if key not in _enum_items:
			_enum_items[key] = [option + (index,) for index, option in enumerate(options)]
		return _enum_items[key]
	
	def get(self):
		stored = getattr(self, storage)
		for identifier, *_, number in items(self, None):
			if identifier == stored:
				return number
		return 0
	
	def set(self, value):
		for identifier, *_, number in items(self, None):
			if number == value:
				setattr(self, storage, identifier)
				return
	
	return {'items': items, 'get': get, 'set': set}

###########################################################################
# Project level reformat rules

class PRODUCTIONKIT_PG_image_format(bpy.types.PropertyGroup):
	match: bpy.props.StringProperty(
		name="Match",
		description="Text to find in image names (not case sensitive), the first matching rule is applied",
		default="",
		maxlen=4096)
	colorspace_name: bpy.props.StringProperty(
		default="sRGB",
		options={'HIDDEN'})
	colorspace: bpy.props.EnumProperty(
		name="Color Space",
		description="Set matching images to this color space",
		**native_enum(_native_colorspaces, "colorspace_name", "Color space not found in the current OpenColorIO configuration"))
	alpha_mode_name: bpy.props.StringProperty(
		default="STRAIGHT",
		options={'HIDDEN'})
	alpha_mode: bpy.props.EnumProperty(
		name="Alpha Mode",
		description="Set matching images to this alpha mode",
		**native_enum(_native_alpha_modes, "alpha_mode_name", "Alpha mode not available in this version of Blender"))

class PRODUCTIONKIT_UL_image_formats(bpy.types.UIList):
	def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
		row = layout.row(align=True)
		row.prop(item, "match", text="", emboss=False, icon='VIEWZOOM')
		settings = row.row(align=True)
		settings.active = bool(item.match)
		settings.prop(item, "colorspace", text="")
		settings.prop(item, "alpha_mode", text="")
	
	def filter_items(self, context, data, propname):
		items = getattr(data, propname)
		flags = bpy.types.UI_UL_list.filter_items_by_name(self.filter_name, self.bitflag_filter_item, items, "match") if self.filter_name else []
		return flags, []

class PRODUCTIONKIT_OT_image_format_add(bpy.types.Operator):
	bl_idname = "productionkit.image_format_add"
	bl_label = "Add Reformat Rule"
	bl_description = "Add a new image name match rule below the active one"
	bl_options = {'REGISTER', 'UNDO'}
	
	def execute(self, context):
		scene = context.scene
		formats = scene.productionkit_image_formats
		formats.add()
		index = min(scene.productionkit_image_formats_index + 1, len(formats) - 1)
		formats.move(len(formats) - 1, index)
		scene.productionkit_image_formats_index = index
		return {'FINISHED'}

class PRODUCTIONKIT_OT_image_format_remove(bpy.types.Operator):
	bl_idname = "productionkit.image_format_remove"
	bl_label = "Remove Reformat Rule"
	bl_description = "Remove the active image name match rule"
	bl_options = {'REGISTER', 'UNDO'}
	
	@classmethod
	def poll(cls, context):
		return 0 <= context.scene.productionkit_image_formats_index < len(context.scene.productionkit_image_formats)
	
	def execute(self, context):
		scene = context.scene
		scene.productionkit_image_formats.remove(scene.productionkit_image_formats_index)
		scene.productionkit_image_formats_index = max(0, min(scene.productionkit_image_formats_index, len(scene.productionkit_image_formats) - 1))
		return {'FINISHED'}

class PRODUCTIONKIT_OT_image_format_move(bpy.types.Operator):
	bl_idname = "productionkit.image_format_move"
	bl_label = "Move Reformat Rule"
	bl_description = "Move the active image name match rule, rules higher in the list take priority"
	bl_options = {'REGISTER', 'UNDO'}
	
	direction: bpy.props.EnumProperty(items=[('UP', 'Up', ''), ('DOWN', 'Down', '')])
	
	@classmethod
	def poll(cls, context):
		return len(context.scene.productionkit_image_formats) > 1
	
	def execute(self, context):
		scene = context.scene
		index = scene.productionkit_image_formats_index
		target = index - 1 if self.direction == 'UP' else index + 1
		if not 0 <= target < len(scene.productionkit_image_formats):
			return {'CANCELLED'}
		scene.productionkit_image_formats.move(index, target)
		scene.productionkit_image_formats_index = target
		return {'FINISHED'}

###########################################################################
# Reload and reformat images

def _apply(image, attribute, value):
	try:
		setattr(image, attribute, value)
		return True
	except TypeError:
		return False

class PRODUCTIONKIT_OT_image_reload(bpy.types.Operator):
	bl_idname = "productionkit.image_reload"
	bl_label = "Reload All"
	bl_description = "Reload all images that don't have unsaved changes in Blender"
	bl_options = {'REGISTER', 'UNDO'}
	
	def execute(self, context):
		count = 0
		for image in bpy.data.images:
			# Prevent reloading of files that have unsaved changes in Blender
			if not image.is_dirty:
				image.reload()
				count += 1
		self.report({'INFO'}, f"Reloaded {count} images")
		return {'FINISHED'}

class PRODUCTIONKIT_OT_image_reformat(bpy.types.Operator):
	bl_idname = "productionkit.image_reformat"
	bl_label = "Reformat All"
	bl_description = "Update the colour space and alpha mode of all images using the first matching name rule"
	bl_options = {'REGISTER', 'UNDO'}
	
	@classmethod
	def poll(cls, context):
		return any(rule.match for rule in context.scene.productionkit_image_formats)
	
	def execute(self, context):
		rules = [(rule.match.lower(), rule.colorspace_name, rule.alpha_mode_name) for rule in context.scene.productionkit_image_formats if rule.match]
		missing = set()
		count = 0
		
		for image in bpy.data.images:
			image_name = image.name.lower()
			for match, colorspace, alpha_mode in rules:
				if match in image_name:
					if not _apply(image.colorspace_settings, "name", colorspace):
						missing.add(colorspace)
					if not _apply(image, "alpha_mode", alpha_mode):
						missing.add(alpha_mode)
					count += 1
					break
		
		if missing:
			self.report({'WARNING'}, "Settings not available: " + ", ".join(sorted(missing)))
		else:
			self.report({'INFO'}, f"Reformatted {count} images")
		return {'FINISHED'}

###########################################################################
# Find and replace image paths

class PRODUCTIONKIT_OT_image_path_swap(bpy.types.Operator):
	bl_idname = "productionkit.image_path_swap"
	bl_label = "Swap Find and Replace"
	bl_description = "Swap the find and replace strings"
	bl_options = {'REGISTER', 'UNDO'}
	
	def execute(self, context):
		settings = context.scene.productionkit_settings
		
		find = settings.image_path_find
		replace = settings.image_path_replace
		settings.image_path_find = replace
		settings.image_path_replace = find
		return {'FINISHED'}

class PRODUCTIONKIT_OT_image_path_replace(bpy.types.Operator):
	bl_idname = "productionkit.image_path_replace"
	bl_label = "Replace All"
	bl_description = "Find and replace a string in the file path/name of all images (no validity checks, assumes new file paths/names already exist)"
	bl_options = {'REGISTER', 'UNDO'}

	@classmethod
	def poll(cls, context):
		return bool(context.scene and context.scene.productionkit_settings.image_path_find)
	
	def execute(self, context):
		settings = context.scene.productionkit_settings
		
		find = settings.image_path_find
		replace = settings.image_path_replace
		if not find:
			return {'CANCELLED'}
		
		changed = 0
		skipped = 0
		failed = 0
		for image in bpy.data.images:
			# Skip linked images (read-only), and built-in or generated images (Render Result, Viewer Node, generated buffers)
			if image.library is not None or image.source in {'VIEWER', 'GENERATED'}:
				skipped += 1
				continue
			# Prevent replacing files that have unsaved changes in Blender
			if image.is_dirty:
				skipped += 1
				continue
			try:
				new_filepath = image.filepath.replace(find, replace)
				new_name = image.name.replace(find, replace)
				# Only assign (and count) values that actually change
				if new_filepath == image.filepath and new_name == image.name:
					continue
				if new_filepath != image.filepath:
					image.filepath = new_filepath
				if new_name != image.name:
					image.name = new_name
				changed += 1
			except Exception as exc:
				failed += 1
				print(f"Could not update image {image.name}: {exc}")
#			image.reload()
		settings.image_path_find = replace
		settings.image_path_replace = find
		
		message = f"Updated {changed} image(s), skipped {skipped}"
		if failed:
			self.report({'WARNING'}, message + f", {failed} failed (see console)")
		else:
			self.report({'INFO'}, message)
		return {'FINISHED'}

###########################################################################
# UI rendering class

# Shared implementation, subclassed once per editor type below
class UpdateImagesPanel:
	bl_label = "Update Images"
	bl_region_type = 'UI'
	bl_order = 20
	bl_options = {'DEFAULT_CLOSED'}
	
	def draw(self, context):
		scene = context.scene
		settings = scene.productionkit_settings
		layout = self.layout
		layout.use_property_decorate = False # No animation
		
		# Reload images
		layout.operator(PRODUCTIONKIT_OT_image_reload.bl_idname, icon='FILE_REFRESH')
		
		# Find and replace image paths
		layout.separator()
		row = layout.row(align=True)
		row.prop(settings, 'image_path_find', text='')
		row.operator(PRODUCTIONKIT_OT_image_path_swap.bl_idname, text='', icon='FILE_REFRESH')
		row.prop(settings, 'image_path_replace', text='')
		row.operator(PRODUCTIONKIT_OT_image_path_replace.bl_idname)
		
		# Reformat images
		layout.separator()
		row = layout.row()
		row.template_list("PRODUCTIONKIT_UL_image_formats", "", scene, "productionkit_image_formats", scene, "productionkit_image_formats_index", rows=3)
		col = row.column(align=True)
		col.operator(PRODUCTIONKIT_OT_image_format_add.bl_idname, text='', icon='ADD')
		col.operator(PRODUCTIONKIT_OT_image_format_remove.bl_idname, text='', icon='REMOVE')
		col.separator()
		col.operator(PRODUCTIONKIT_OT_image_format_move.bl_idname, text='', icon='TRIA_UP').direction = 'UP'
		col.operator(PRODUCTIONKIT_OT_image_format_move.bl_idname, text='', icon='TRIA_DOWN').direction = 'DOWN'
		layout.operator(PRODUCTIONKIT_OT_image_reformat.bl_idname, text='Reformat All', icon='RENDERLAYERS')

class PRODUCTIONKIT_PT_update_images_node(UpdateImagesPanel, bpy.types.Panel):
	bl_idname = "PRODUCTIONKIT_PT_update_images_node"
	bl_space_type = 'NODE_EDITOR'
	category_preference = "image_category_node"

class PRODUCTIONKIT_PT_update_images_image(UpdateImagesPanel, bpy.types.Panel):
	bl_idname = "PRODUCTIONKIT_PT_update_images_image"
	bl_space_type = 'IMAGE_EDITOR'
	category_preference = "image_category_image"



# ---------------------------------------------------------------------------
# Register classes
# ---------------------------------------------------------------------------

classes = [
	PRODUCTIONKIT_PG_image_format,
	PRODUCTIONKIT_UL_image_formats,
	PRODUCTIONKIT_OT_image_format_add,
	PRODUCTIONKIT_OT_image_format_remove,
	PRODUCTIONKIT_OT_image_format_move,
	PRODUCTIONKIT_OT_image_reload,
	PRODUCTIONKIT_OT_image_reformat,
	PRODUCTIONKIT_OT_image_path_swap,
	PRODUCTIONKIT_OT_image_path_replace,
]

panels = [
	PRODUCTIONKIT_PT_update_images_node,
	PRODUCTIONKIT_PT_update_images_image,
]


def register():
	# Register classes
	for cls in classes:
		bpy.utils.register_class(cls)
	# Add settings
	bpy.types.Scene.productionkit_image_formats = bpy.props.CollectionProperty(type=PRODUCTIONKIT_PG_image_format)
	bpy.types.Scene.productionkit_image_formats_index = bpy.props.IntProperty(default=0)
	# Register panels
	utility_panel.register_panels(panels)


def unregister():
	# Unregister panels
	utility_panel.unregister_panels(panels)
	# Remove settings
	del bpy.types.Scene.productionkit_image_formats_index
	del bpy.types.Scene.productionkit_image_formats
	# Unregister classes
	for cls in reversed(classes):
		bpy.utils.unregister_class(cls)
