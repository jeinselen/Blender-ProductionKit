import bpy
from bpy.app.handlers import persistent

###########################################################################
# Legacy property migration
#
#	Properties were renamed to the productionkit_ prefix. Blender keeps the values of
#	unregistered properties as raw custom properties on the datablock, so they can be
#	copied across under the new name (preserving nested groups, collections, and enum
#	values exactly) and the old entries removed.
#
#	Values already set under the new name always win; nothing is overwritten.
#
#	Add-on preferences can't be migrated this way (Blender doesn't expose their raw
#	properties to Python), so renamed preference fields return to their defaults.

# {old name: new name}
SCENE_RENAMES = {
	"production_kit_settings": "productionkit_settings",
	"palette_local": "productionkit_palette",
	"production_kit_image_formats": "productionkit_image_formats",
	"production_kit_image_formats_index": "productionkit_image_formats_index",
}

WORKSPACE_RENAMES = {
	"production_kit_follow_scene": "productionkit_follow_scene",
}



# Blender 5.0+ stores properties registered through bpy.props in a separate "system" group;
# earlier versions (and any custom properties) use the datablock itself. Old files may hold
# the values in either place, so both are searched and the result is written where the
# registered property will read it.
def _storages(block):
	getter = getattr(block, "bl_system_properties_get", None)
	system = getter(do_create=True) if getter else None
	return [system, block] if system is not None else [block]



# Convert an ID property value into plain Python data that can be assigned back
def _plain(value):
	if hasattr(value, "keys") and hasattr(value, "items"):
		return {key: _plain(item) for key, item in value.items()}
	if hasattr(value, "to_list"):
		return value.to_list()
	if isinstance(value, (str, bytes)):
		return value
	try:
		return [_plain(item) for item in value]
	except TypeError:
		return value



# Reading a property through the Python API can lazily create an empty value under the new
# name, so empty groups and lists, zeros, false, and empty strings count as "not yet set"
def _is_blank(value):
	if isinstance(value, dict):
		return all(_is_blank(item) for item in value.values())
	if isinstance(value, list):
		return len(value) == 0
	return not value



# Move raw properties from the old name to the new name on a single datablock
def _migrate_block(block, renames):
	storages = _storages(block)
	destination = storages[0]
	migrated = 0
	for old, new in renames.items():
		source = next((s for s in storages if old in s.keys()), None)
		if source is None:
			continue
		# A value already set under the new name wins, and the old value is left untouched
		if new in destination.keys() and not _is_blank(_plain(destination[new])):
			continue
		value = _plain(source[old])
		# Group values can't be assigned over an existing group
		if new in destination.keys():
			del destination[new]
		destination[new] = value
		del source[old]
		migrated += 1
	return migrated



def migrate_file_data():
	migrated = 0
	for scene in bpy.data.scenes:
		if scene.library is None:
			migrated += _migrate_block(scene, SCENE_RENAMES)
	workspaces = 0
	for workspace in bpy.data.workspaces:
		if workspace.library is None:
			workspaces += _migrate_block(workspace, WORKSPACE_RENAMES)
	# Resume scene following if a migrated workspace had it enabled
	if workspaces:
		from . import sequence_scene
		sequence_scene._on_load_post()
	return migrated + workspaces



@persistent
def _on_load_post(*args):
	migrate_file_data()



# Deferred so that bpy.data is available when the extension is enabled at startup
def _deferred():
	migrate_file_data()
	return None



###########################################################################
# Registration

def register():
	if _on_load_post not in bpy.app.handlers.load_post:
		bpy.app.handlers.load_post.append(_on_load_post)
	# Migrate the file that is already open
	bpy.app.timers.register(_deferred, first_interval=0.0)



def unregister():
	if _on_load_post in bpy.app.handlers.load_post:
		bpy.app.handlers.load_post.remove(_on_load_post)
	if bpy.app.timers.is_registered(_deferred):
		bpy.app.timers.unregister(_deferred)
