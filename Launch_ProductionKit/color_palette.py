import bpy
import os

from . import utility_panel

#prefs = bpy.context.preferences.addons[__package__].preferences
#settings = bpy.context.scene.productionkit_settings

###########################################################################
# Property group definition

# Define the property group for color palette
class PRODUCTIONKIT_PG_color_palette(bpy.types.PropertyGroup):
	name: bpy.props.StringProperty(
		name='Name',
		default='Color'
	)
	color: bpy.props.FloatVectorProperty(
		name="Color",
		subtype='COLOR',
		size=4,
		default=(1.0, 1.0, 1.0, 1.0)
	)

###########################################################################
# Palette management operators

class PRODUCTIONKIT_OT_palette_add_color(bpy.types.Operator):
	bl_idname = "productionkit.palette_add_color"
	bl_label = "Add Color"
	bl_options = {'REGISTER', 'UNDO'}
	
	def execute(self, context):
		palette = context.scene.productionkit_palette.add()
		palette.name = f"Color {len(context.scene.productionkit_palette)}"
		# This operator may be called when no palette exists yet, so it's important to enter edit mode to allow saving
		bpy.context.scene.productionkit_settings.palette_edit = True
		return {'FINISHED'}

class PRODUCTIONKIT_OT_palette_remove_color(bpy.types.Operator):
	bl_idname = "productionkit.palette_remove_color"
	bl_label = "Remove Color Palette"
	bl_options = {'REGISTER', 'UNDO'}
	
	palette_index: bpy.props.IntProperty()
	
	def execute(self, context):
		context.scene.productionkit_palette.remove(self.palette_index)
		return {'FINISHED'}

class PRODUCTIONKIT_OT_palette_reorder_color(bpy.types.Operator):
	bl_idname = "productionkit.palette_reorder_color"
	bl_label = "Reorder Color Palette"
	bl_options = {'REGISTER', 'UNDO'}
	
	palette_index: bpy.props.IntProperty()
	new_index: bpy.props.IntProperty()
	
	def execute(self, context):
		context.scene.productionkit_palette.move(self.palette_index, self.new_index)
		return {'FINISHED'}

class PRODUCTIONKIT_OT_palette_copy_color(bpy.types.Operator):
	bl_idname = "productionkit.palette_copy_color"
	bl_label = "Copy Color"
	
	palette_index: bpy.props.IntProperty()
	
	def execute(self, context):
		palette = context.scene.productionkit_palette[self.palette_index]
		color_str = '[' + ", ".join([str(value) for value in palette.color]) + ']'
		context.window_manager.clipboard = color_str
		return {'FINISHED'}

###########################################################################
# Palette editing operators

# Edit Palette
class PRODUCTIONKIT_OT_palette_edit(bpy.types.Operator):
	bl_idname = "productionkit.palette_edit"
	bl_label = "Edit"
	
	def execute(self, context):
		error = load_palette_from_file(context.preferences.addons[__package__].preferences.palette_file_location)
		if error:
			# The current palette is kept, so editing can still start (for example to create the first palette file)
			self.report({'WARNING'}, f"Could not load palette, keeping the current one: {error}")
		bpy.context.scene.productionkit_settings.palette_edit = True
		return {'FINISHED'}

# Save Palette
class PRODUCTIONKIT_OT_palette_save(bpy.types.Operator):
	bl_idname = "productionkit.palette_save"
	bl_label = "Save"
	
	def execute(self, context):
		error = save_palette_to_file(context.preferences.addons[__package__].preferences.palette_file_location)
		if error:
			# Stay in Edit mode so the palette isn't lost or mistaken for saved
			self.report({'ERROR'}, f"Could not save palette: {error}")
			return {'CANCELLED'}
		bpy.context.scene.productionkit_settings.palette_edit = False
		return {'FINISHED'}

# Load Palette Operator
class PRODUCTIONKIT_OT_palette_load(bpy.types.Operator):
	bl_idname = "productionkit.palette_load"
	bl_label = "Load Palette"
	
	def execute(self, context):
		error = load_palette_from_file(context.preferences.addons[__package__].preferences.palette_file_location)
		if error:
			self.report({'WARNING'}, f"Could not load palette, keeping the current one: {error}")
		bpy.context.scene.productionkit_settings.palette_edit = False
		return {'FINISHED'}

###########################################################################
# Palette open/save functions

def save_palette_to_file(filepath):
	try:
		filepath = os.path.join(filepath, bpy.context.preferences.addons[__package__].preferences.palette_file_name)
		filepath = bpy.path.abspath(filepath)
			
		with open(filepath, 'w') as file:
			for palette in bpy.context.scene.productionkit_palette:
				color = ",".join([str(value) for value in palette.color])
				file.write(f"{palette.name}={color}\n")
		return None
	except Exception as exc:
		print(str(exc) + " | Error in Production Kit save palette file function")
		return str(exc)

def load_palette_from_file(filepath):
	# Returns the error message on failure (or None); the scene palette is only replaced once the whole file has been parsed
	try:
		filepath = os.path.join(filepath, bpy.context.preferences.addons[__package__].preferences.palette_file_name)
		filepath = bpy.path.abspath(filepath)
		
		colors = []
		with open(filepath, 'r') as file:
			for line in file.readlines():
				if not line.strip():
					continue
				name, color_str = line.strip().split('=')
				color_values = [float(value) for value in color_str.split(',')]
				colors.append((name, color_values))
		
		bpy.context.scene.productionkit_palette.clear()
		for name, color_values in colors:
			palette = bpy.context.scene.productionkit_palette.add()
			palette.name = name
			palette.color = color_values
		return None
	except Exception as exc:
		print(str(exc) + " | Error in Production Kit load palette file function")
		return str(exc)



###########################################################################
# UI rendering class

# Shared implementation, subclassed once per editor type below
class ColorPalettePanel:
	bl_label = "Color Palette"
	bl_region_type = "UI"
	bl_category = "Launch"
	bl_order = 21
	bl_options = {'DEFAULT_CLOSED'}
	
	@classmethod
	def poll(cls, context):
		return True #len(bpy.data.filepath) > 0
	
	def draw(self, context):
		try:
			layout = self.layout
			layout.use_property_decorate = False # No animation
			
			# If project file isn't saved yet
			if not bpy.data.filepath:
				box = layout.box()
				col = box.column(align=True)
				col.label(text='Project must be saved first')
				col.label(text='to create or load color palette')
			else:
				# If no local palette entries exist yet
				if len(context.scene.productionkit_palette) < 1:
					# Check for local file
					filepath = os.path.join(context.preferences.addons[__package__].preferences.palette_file_location, context.preferences.addons[__package__].preferences.palette_file_name)
					filepath = bpy.path.abspath(filepath)
					if os.path.isfile(filepath):
						layout.operator(PRODUCTIONKIT_OT_palette_load.bl_idname, text="Load Palette", icon='FILE') # FILE FILE_BLANK FILE_CACHE FILE_REFRESH
					else:
						layout.operator(PRODUCTIONKIT_OT_palette_add_color.bl_idname, text='Create Palette', icon='ADD')
				else:
					# If in edit mode
					if bpy.context.scene.productionkit_settings.palette_edit:
						edit_grid = layout.grid_flow(row_major=False, columns=0, even_columns=True, even_rows=True, align=False)
						for index, color in enumerate(context.scene.productionkit_palette):
							row = edit_grid.row(align=False)
							row.prop(color, "color", text='')
							row.prop(color, "name", text='')
							buttons = row.row(align=True)
							move_up = buttons.operator(PRODUCTIONKIT_OT_palette_reorder_color.bl_idname, text='', icon='TRIA_UP')
							move_up.palette_index = index
							move_up.new_index = index - 1
							move_down = buttons.operator(PRODUCTIONKIT_OT_palette_reorder_color.bl_idname, text='', icon='TRIA_DOWN')
							move_down.palette_index = index
							move_down.new_index = index + 1
							buttons.operator(PRODUCTIONKIT_OT_palette_remove_color.bl_idname, text='', icon='X').palette_index = index
						layout.operator(PRODUCTIONKIT_OT_palette_add_color.bl_idname, icon='ADD') # ADD PLUS PRESET_NEW
						row = layout.row()
						row.operator(PRODUCTIONKIT_OT_palette_load.bl_idname, text='Cancel', icon='CANCEL')
						row.operator(PRODUCTIONKIT_OT_palette_save.bl_idname, icon='CURRENT_FILE') # CURRENT_FILE
					# Standard display
					else:
						display_grid = layout.grid_flow(row_major=False, columns=0, even_columns=True, even_rows=True, align=False)
						for index, color in enumerate(context.scene.productionkit_palette):
							row = display_grid.grid_flow(row_major=True, columns=2, even_columns=True, even_rows=True, align=True)
							row.prop(color, "color", text='')
							row.operator(PRODUCTIONKIT_OT_palette_copy_color.bl_idname, text=color.name, icon='COPYDOWN').palette_index = index
						row = layout.row()
						row.operator(PRODUCTIONKIT_OT_palette_edit.bl_idname, icon='PREFERENCES') # PREFERENCES
				
		except Exception as exc:
			print(str(exc) + " | Error in Production Kit palette panel")

class PRODUCTIONKIT_PT_color_palette_view3d(ColorPalettePanel, bpy.types.Panel):
	bl_idname = "PRODUCTIONKIT_PT_color_palette_view3d"
	bl_space_type = "VIEW_3D"
	category_preference = "palette_category_view3d"

class PRODUCTIONKIT_PT_color_palette_node(ColorPalettePanel, bpy.types.Panel):
	bl_idname = "PRODUCTIONKIT_PT_color_palette_node"
	bl_space_type = "NODE_EDITOR"
	category_preference = "palette_category_node"



# ---------------------------------------------------------------------------
# Register classes
# ---------------------------------------------------------------------------

classes = [
	PRODUCTIONKIT_PG_color_palette,
	PRODUCTIONKIT_OT_palette_add_color,
	PRODUCTIONKIT_OT_palette_remove_color,
	PRODUCTIONKIT_OT_palette_reorder_color,
	PRODUCTIONKIT_OT_palette_copy_color,
	PRODUCTIONKIT_OT_palette_edit,
	PRODUCTIONKIT_OT_palette_save,
	PRODUCTIONKIT_OT_palette_load,
]

panels = [
	PRODUCTIONKIT_PT_color_palette_view3d,
	PRODUCTIONKIT_PT_color_palette_node,
]

def register():
	# Register classes
	for cls in classes:
		bpy.utils.register_class(cls)
	# Register panels
	utility_panel.register_panels(panels)
	# Add settings
	bpy.types.Scene.productionkit_palette = bpy.props.CollectionProperty(type=PRODUCTIONKIT_PG_color_palette)


def unregister():
	# Remove settings
	del bpy.types.Scene.productionkit_palette
	# Unregister panels
	utility_panel.unregister_panels(panels)
	# Unregister classes
	for cls in reversed(classes):
		bpy.utils.unregister_class(cls)
