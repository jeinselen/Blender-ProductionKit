import bpy

###########################################################################
# Main class

class PRODUCTIONKIT_OT_set_viewport_shading(bpy.types.Operator):
	bl_idname = "productionkit.set_viewport_shading"
	bl_label = "Set Viewport Shading"
	bl_description = "Sets viewport shading mode"
	
	rendertype: bpy.props.StringProperty()
	
	@classmethod
	def poll(cls, context):
		return context.area is not None and context.area.type == 'VIEW_3D'
	
	def execute(self, context):
		context.area.spaces[0].shading.type = self.rendertype
#		context.space_data.shading.type = self.rendertype
		return {'FINISHED'}

###########################################################################
# Menu UI

def draw_view3d_view_menu(self, context):
	self.layout.separator()
	op0 = self.layout.operator(PRODUCTIONKIT_OT_set_viewport_shading.bl_idname, text = "Wireframe", icon = "SHADING_WIRE")
	op0.rendertype = "WIREFRAME"
	op1 = self.layout.operator(PRODUCTIONKIT_OT_set_viewport_shading.bl_idname, text = "Solid", icon = "SHADING_SOLID")
	op1.rendertype = "SOLID"
	op2 = self.layout.operator(PRODUCTIONKIT_OT_set_viewport_shading.bl_idname, text = "Preview", icon = "SHADING_TEXTURE")
	op2.rendertype = "MATERIAL"
	op3 = self.layout.operator(PRODUCTIONKIT_OT_set_viewport_shading.bl_idname, text = "Rendered", icon = "SHADING_RENDERED")
	op3.rendertype = "RENDERED"



# ---------------------------------------------------------------------------
# Register classes
# ---------------------------------------------------------------------------

classes = [
	PRODUCTIONKIT_OT_set_viewport_shading,
]

keymaps = []


def _add_keymap_item(keymap, key, rendertype):
	keymap_item = keymap.keymap_items.new(PRODUCTIONKIT_OT_set_viewport_shading.bl_idname, key, 'PRESS')
	keymap_item.properties.rendertype = rendertype
	keymaps.append((keymap, keymap_item))


def register():
	for cls in classes:
		bpy.utils.register_class(cls)
	bpy.types.VIEW3D_MT_view.append(draw_view3d_view_menu)

	wm = bpy.context.window_manager
	kc = wm.keyconfigs.addon
	if kc:
		km = kc.keymaps.new(name='3D View', space_type='VIEW_3D')
		_add_keymap_item(km, 'NUMPAD_1', 'WIREFRAME')
		_add_keymap_item(km, 'NUMPAD_2', 'SOLID')
		_add_keymap_item(km, 'NUMPAD_3', 'MATERIAL')
		_add_keymap_item(km, 'NUMPAD_0', 'RENDERED')


def unregister():
	for km, kmi in keymaps:
		km.keymap_items.remove(kmi)
	keymaps.clear()
	bpy.types.VIEW3D_MT_view.remove(draw_view3d_view_menu)
	for cls in reversed(classes):
		bpy.utils.unregister_class(cls)
