import bpy
from mathutils import Quaternion

###########################################################################
# Rotation helpers

def _get_rotation(obj):
	mode = obj.rotation_mode
	if mode == 'QUATERNION':
		return mode, obj.rotation_quaternion.copy()
	if mode == 'AXIS_ANGLE':
		return mode, tuple(obj.rotation_axis_angle)
	return mode, obj.rotation_euler.copy()

def _to_quaternion(mode, value):
	if mode == 'QUATERNION':
		return value
	if mode == 'AXIS_ANGLE':
		return Quaternion(value[1:], value[0])
	return value.to_quaternion()

def _set_rotation(obj, rotation):
	source_mode, value = rotation
	target_mode = obj.rotation_mode
	if source_mode == target_mode:
		if target_mode == 'QUATERNION':
			obj.rotation_quaternion = value
		elif target_mode == 'AXIS_ANGLE':
			obj.rotation_axis_angle = value
		else:
			obj.rotation_euler = value
		return
	
	quaternion = _to_quaternion(source_mode, value)
	if target_mode == 'QUATERNION':
		obj.rotation_quaternion = quaternion
	elif target_mode == 'AXIS_ANGLE':
		axis, angle = quaternion.to_axis_angle()
		obj.rotation_axis_angle = (angle, *axis)
	else:
		obj.rotation_euler = quaternion.to_euler(target_mode, obj.rotation_euler)

###########################################################################
# Main class

class PRODUCTIONKIT_OT_cycle_transforms(bpy.types.Operator):
	"""Cycle transforms of selected objects"""
	bl_label = "Cycle Item Transforms"
	bl_idname = "productionkit.cycle_transforms"
	bl_options = {'REGISTER', 'UNDO'}
	
	@classmethod
	def poll(cls, context):
		return (context.mode == 'OBJECT' and len(context.selected_objects) >= 2)
	
	def execute(self, context):
		selected_objects = context.selected_objects
		
		if len(selected_objects) < 2:
			self.report({'WARNING'}, "At least 2 objects must be selected")
			return {'CANCELLED'}
		
		# Store transforms
		transforms = []
		for obj in selected_objects:
			transforms.append({
				'location': obj.location.copy(),
				'rotation': _get_rotation(obj),
				'scale': obj.scale.copy()
			})
		
		# Cycle transforms by one position (wrap around)
		cycled_transforms = [transforms[-1]] + transforms[:-1]
		
		# Apply cycled transforms
		for obj, transform in zip(selected_objects, cycled_transforms):
			obj.location = transform['location']
			_set_rotation(obj, transform['rotation'])
			obj.scale = transform['scale']
		
		# Update the scene
		context.view_layer.update()
		
		self.report({'INFO'}, f"Cycled transforms for {len(selected_objects)} objects")
		return {'FINISHED'}

###########################################################################
# Menu UI

def draw_transform_object_menu(self, context):
	# Only show menu item if 2 or more objects are selected
	if len(context.selected_objects) >= 2:
		self.layout.operator(PRODUCTIONKIT_OT_cycle_transforms.bl_idname)

def register():
	bpy.utils.register_class(PRODUCTIONKIT_OT_cycle_transforms)
	bpy.types.VIEW3D_MT_transform_object.append(draw_transform_object_menu)

def unregister():
	bpy.utils.unregister_class(PRODUCTIONKIT_OT_cycle_transforms)
	bpy.types.VIEW3D_MT_transform_object.remove(draw_transform_object_menu)
