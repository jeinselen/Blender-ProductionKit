import bpy
import copy
import hashlib
import json
import os
import shutil
import sys
import uuid
from datetime import datetime, timezone

###########################################################################
# Shortcut Layer: core
#
# Keeps keyboard shortcut customisations in a plain JSON file (outside userpref.blend and outside the
# extension folder) and applies them at runtime through the add-on keyconfig. This module has no
# bpy.types classes; the operators, menus and preferences UI live in shortcut_layer_ui.py.
#
# See KEYMAP_LAYER.md for the design, file format and decisions.
#
#   storage    read / validate / migrate / write the JSON file (atomic, with backups)
#   model      the file's data (plain dicts) is the source of truth while Blender runs
#   apply      build keyconfigs.addon items from the model; remove them; reapply
#   conflicts  compare layer entries with keyconfigs.user (excluding our own items)

FORMAT = "productionkit-shortcuts"
SCHEMA_VERSION = 1
FILE_NAME = "productionkit_shortcuts.json"
BACKUP_FOLDER = "productionkit_shortcuts_backups"
MAX_BACKUPS = 10
BLOCKED_SHOWN = 4  # keymaps named in a "Blocked in ..." conflict before "and N more"

MODIFIERS = ("shift", "ctrl", "alt", "oskey", "hyper")
PLATFORM_NAMES = {"darwin": "macOS", "linux": "Linux", "win32": "Windows"}

# Modes of the layer. Anything other than OK applies nothing, and everything except SKIPPED also refuses to write
MODE_OK = 'OK'            # file read (or doesn't exist yet), layer applied
MODE_CORRUPT = 'CORRUPT'  # file exists but can't be read: nothing applied, nothing written, recovery dialog
MODE_NEWER = 'NEWER'      # file made by a newer Production Kit: nothing applied, nothing written
MODE_SKIPPED = 'SKIPPED'  # user chose "Continue without custom shortcuts this session"

# Rules that translate modifiers between platforms (one-to-one maps, see KEYMAP_LAYER.md section 7.3)
RULE_IDENTITY = {"shift": "shift", "ctrl": "ctrl", "alt": "alt", "oskey": "oskey", "hyper": "hyper"}
RULE_SWAP_CTRL_CMD = {"shift": "shift", "ctrl": "oskey", "alt": "alt", "oskey": "ctrl", "hyper": "hyper"}

EVENT_DEFAULTS = {
	"type": "NONE", "value": "PRESS",
	"shift": False, "ctrl": False, "alt": False, "oskey": False, "hyper": False,
	"any": False, "key_modifier": "NONE", "repeat": False, "direction": "ANY",
}

# Keymap hierarchy, from most to least specific (used for the "Blocked" conflict check)
MODE_KEYMAPS = frozenset({
	"Object Mode", "Object Non-modal", "Mesh", "Curve", "Curves", "Armature", "Pose", "Metaball", "Lattice", "Particle",
	"Point Cloud", "Sculpt", "Sculpt Curves", "Weight Paint", "Vertex Paint", "Image Paint", "Paint Curve", "Font",
	"Grease Pencil", "Grease Pencil Edit Mode", "Grease Pencil Draw Mode", "Grease Pencil Sculpt Mode",
	"Grease Pencil Weight Paint", "Grease Pencil Vertex Paint", "Grease Pencil Selection",
	"Paint Face Mask (Weight, Vertex, Texture)", "Paint Vertex Selection (Weight, Vertex)",
})

# Operator prefix → keymap name, a port of Blender's WM_keymap_guess_opname (which Python can't call)
KEYMAP_PREFIXES = {
	"object.": "Object Mode", "mesh.": "Mesh", "curve.": "Curve", "curves.": "Curves", "armature.": "Armature",
	"pose.": "Pose", "lattice.": "Lattice", "metaball.": "Metaball", "particle.": "Particle", "sculpt.": "Sculpt",
	"sculpt_curves.": "Sculpt Curves", "paint.": "Sculpt", "view3d.": "3D View", "node.": "Node Editor",
	"sequencer.": "Sequencer", "graph.": "Graph Editor", "action.": "Dopesheet", "nla.": "NLA Editor",
	"image.": "Image", "uv.": "UV Editor", "clip.": "Clip", "text.": "Text", "console.": "Console",
	"outliner.": "Outliner", "file.": "File Browser", "info.": "Info", "screen.": "Screen", "wm.": "Window",
	"ui.": "User Interface", "anim.": "Window", "marker.": "Markers", "scene.": "Window", "render.": "Screen",
	"font.": "Font", "grease_pencil.": "Grease Pencil", "mask.": "Mask Editing",
}

# Editor space → keymap name, the fallback when the operator prefix isn't in the table
SPACE_KEYMAPS = {
	"VIEW_3D": "3D View", "NODE_EDITOR": "Node Editor", "SEQUENCE_EDITOR": "Sequencer", "IMAGE_EDITOR": "Image",
	"GRAPH_EDITOR": "Graph Editor", "DOPESHEET_EDITOR": "Dopesheet", "NLA_EDITOR": "NLA Editor",
	"TEXT_EDITOR": "Text", "OUTLINER": "Outliner", "PROPERTIES": "Property Editor", "CLIP_EDITOR": "Clip",
	"FILE_BROWSER": "File Browser", "CONSOLE": "Console", "INFO": "Info", "SPREADSHEET": "Spreadsheet Generic",
}

# Used when the keyconfig doesn't know the keymap yet (name → space_type, region_type)
KEYMAP_SPECS = {
	"3D View": ("VIEW_3D", "WINDOW"), "3D View Generic": ("VIEW_3D", "WINDOW"), "Node Editor": ("NODE_EDITOR", "WINDOW"),
	"Sequencer": ("SEQUENCE_EDITOR", "WINDOW"), "Image": ("IMAGE_EDITOR", "WINDOW"), "Graph Editor": ("GRAPH_EDITOR", "WINDOW"),
	"Dopesheet": ("DOPESHEET_EDITOR", "WINDOW"), "NLA Editor": ("NLA_EDITOR", "WINDOW"), "Text": ("TEXT_EDITOR", "WINDOW"),
	"Outliner": ("OUTLINER", "WINDOW"), "Property Editor": ("PROPERTIES", "WINDOW"), "Clip": ("CLIP_EDITOR", "WINDOW"),
	"File Browser": ("FILE_BROWSER", "WINDOW"), "Console": ("CONSOLE", "WINDOW"), "Info": ("INFO", "WINDOW"),
}

# Menu, panel and asset shelf identifier prefix → editor space (for the keymap a menu or panel shortcut goes in)
UI_PREFIX_SPACES = {
	"VIEW3D_": "VIEW_3D", "NODE_": "NODE_EDITOR", "SEQUENCER_": "SEQUENCE_EDITOR", "IMAGE_": "IMAGE_EDITOR",
	"GRAPH_": "GRAPH_EDITOR", "DOPESHEET_": "DOPESHEET_EDITOR", "NLA_": "NLA_EDITOR", "TEXT_": "TEXT_EDITOR",
	"OUTLINER_": "OUTLINER", "PROPERTIES_": "PROPERTIES", "CLIP_": "CLIP_EDITOR", "FILEBROWSER_": "FILE_BROWSER",
	"CONSOLE_": "CONSOLE", "INFO_": "INFO", "SPREADSHEET_": "SPREADSHEET",
}

# What a menu, pie menu, panel or asset shelf shortcut runs: kind → (operator, noun). The operator's `name` is the type's idname.
UI_COMMANDS = {
	"MENU": ("wm.call_menu", "Menu"),
	"PIE": ("wm.call_menu_pie", "Pie Menu"),
	"PANEL": ("wm.call_panel", "Panel"),
	"SHELF": ("wm.call_asset_shelf_popover", "Asset Shelf"),
}

# Operators Blender binds to property buttons (all take a context-relative `data_path`) → label format
CONTEXT_COMMANDS = {
	"wm.context_toggle": "Toggle {}",
	"wm.context_menu_enum": "{} Menu",
	"wm.context_pie_enum": "{} Pie Menu",
	"wm.context_cycle_enum": "Cycle {}",
}

# Context members a property button's data path can start from. Ties go to the first; otherwise the most specific wins.
CONTEXT_ROOTS = (
	"space_data", "tool_settings", "scene", "view_layer", "object", "active_object", "collection", "workspace", "screen",
	"area", "region", "window", "window_manager", "active_bone", "active_pose_bone", "active_node", "active_strip",
	"sequencer_scene",
)
# Roots whose ID pointers (object.data, object.active_material, scene.world, space_data.image, ...) are roots too
CONTEXT_ID_PARENTS = ("space_data", "scene", "object")
PAINT_SETTINGS = (
	"sculpt", "vertex_paint", "weight_paint", "image_paint", "uv_sculpt", "curves_sculpt", "gpencil_paint",
	"gpencil_sculpt_paint", "gpencil_weight_paint", "gpencil_vertex_paint",
)
MAX_ARRAY_ITEMS = 8  # boolean arrays up to this length get one right-click item per element


class ShortcutError(Exception):
	"""An expected failure (unwritable file, read-only mode, ...) with text that is safe to show to the user"""


###########################################################################
# Platform handling

def current_platform():
	"""'darwin', 'linux' or 'win32'. A function (not a constant) so tests can pretend to be another system."""
	return "linux" if sys.platform.startswith("linux") else sys.platform


def platform_name(platform):
	return PLATFORM_NAMES.get(platform, platform)


def rule_is_valid(rule):
	"""A modifier map must name all five modifiers and be one-to-one, so two shortcuts can never collapse into one"""
	return (isinstance(rule, dict) and set(rule) == set(MODIFIERS)
		and all(value in MODIFIERS for value in rule.values())
		and len(set(rule.values())) == len(MODIFIERS))


def invert_rule(rule):
	return {target: source for source, target in rule.items()}


def rule_key(source, target):
	"""Alphabetical, so one pair of platforms always has one rule, whichever system edits it"""
	return "{}>{}".format(*sorted((source, target)))


def get_rule(data, source, target):
	"""The modifier map for source → target platform, derived from the stored rule (inverted when stored the other way
	round), or None when there is no rule"""
	if source == target:
		return dict(RULE_IDENTITY)
	rules = data.get("modifier_translation", {})
	direct = rules.get(f"{source}>{target}")
	if rule_is_valid(direct):
		return dict(direct)
	reverse = rules.get(f"{target}>{source}")
	if rule_is_valid(reverse):
		return invert_rule(reverse)
	return None


def set_rule(data, source, target, rule):
	"""Store the modifier map for source → target. Raises ValueError when it isn't one-to-one."""
	if not rule_is_valid(rule):
		raise ValueError("Each modifier must map to a different modifier")
	rules = data.setdefault("modifier_translation", {})
	if f"{target}>{source}" in rules and f"{source}>{target}" not in rules:
		rules[f"{target}>{source}"] = invert_rule(rule)
	else:
		key = rule_key(source, target)
		rules[key] = dict(rule) if key == f"{source}>{target}" else invert_rule(rule)


def translate_event(event, rule):
	out = dict(event)
	for modifier in MODIFIERS:
		out[modifier] = False
	for modifier in MODIFIERS:
		if event.get(modifier):
			out[rule[modifier]] = event[modifier]
	return out


###########################################################################
# State

def new_data():
	return {
		"format": FORMAT,
		"schema_version": SCHEMA_VERSION,
		"enabled": True,
		"modifier_translation": {},
		"entries": [],
		"disabled_base_items": [],
	}


class _State:
	def __init__(self):
		self.applied = []           # (keymap, keymap item, entry key) added to keyconfigs.addon
		self.recovery_shown = False
		self.timer_attempts = 0
		self.reset()

	def reset(self):
		self.data = new_data()
		self.mode = MODE_OK
		self.error = ""             # why the layer isn't applied (parse error text, newer schema, ...)
		self.exists = False
		self.mtime = None
		self.digest = None          # sha256 of the file bytes at the last load or save
		self.deleted = set()        # entry ids removed since the last load (so a merge doesn't bring them back)
		self.migrated_from = None   # schema version of a file that was migrated in memory (backed up on first save)
		self.status = {}            # entry key → {'invalid', 'unresolved', 'warnings', 'note'}
		self.conflicts = {}         # entry key → [(kind, text)]
		self.expand = set()         # entry keys whose item is open in the preferences list (kept across a rebuild of the items)
		self.snapshots = {}         # entry key → operator properties read back from the item when it was applied
		self.sync_error = ""        # why the last in-place edit couldn't be saved


state = _State()


def entries():
	return state.data["entries"]


def entry_key(entry, index):
	"""Entries are matched by their id; a damaged entry without one is addressed by its position"""
	identifier = entry.get("id") if isinstance(entry, dict) else None
	return identifier if isinstance(identifier, str) and identifier else f"#{index}"


def find_entry(key):
	for index, entry in enumerate(entries()):
		if entry_key(entry, index) == key:
			return entry
	return None


def can_write():
	return state.mode == MODE_OK


def _now():
	return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


###########################################################################
# Storage: location

def directory():
	"""Each Blender version's own config folder, next to userpref.blend. PK_SHORTCUTS_DIR is for the tests."""
	override = os.environ.get("PK_SHORTCUTS_DIR")
	return override if override else bpy.utils.user_resource('CONFIG')


def file_path():
	return os.path.join(directory(), FILE_NAME)


def backup_directory():
	return os.path.join(directory(), BACKUP_FOLDER)


def _real_path():
	"""Resolve a symlink, so writes go through it and never replace the link itself"""
	return os.path.realpath(file_path())


def extension_version():
	try:
		import tomllib
		with open(os.path.join(os.path.dirname(__file__), "blender_manifest.toml"), "rb") as manifest:
			return str(tomllib.load(manifest).get("version", ""))
	except Exception:
		return ""


def serialize(data):
	"""Pretty-printed with sorted keys and the model's entry order, so diffs stay small"""
	return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


###########################################################################
# Storage: reading, validating and migrating

# schema version → function that upgrades data of that version to the next one
MIGRATIONS = {}


def migrate(data):
	"""Step the data up one schema version at a time"""
	version = data.get("schema_version", 1)
	while version < SCHEMA_VERSION:
		data = MIGRATIONS[version](data)
		version += 1
		data["schema_version"] = version
	return data


def _normalize(data):
	data.setdefault("enabled", True)
	data["enabled"] = bool(data["enabled"])
	if not isinstance(data.get("modifier_translation"), dict):
		data["modifier_translation"] = {}
	if not isinstance(data.get("disabled_base_items"), list):
		data["disabled_base_items"] = []
	return data


def _parse(raw):
	"""Bytes → data, raising ShortcutError (with the line and column when it's a JSON error) for a damaged file"""
	try:
		data = json.loads(raw.decode("utf-8"))
	except json.JSONDecodeError as error:
		raise ShortcutError(f"Line {error.lineno}, column {error.colno}: {error.msg}")
	except (UnicodeDecodeError, ValueError) as error:
		raise ShortcutError(str(error))
	if not isinstance(data, dict):
		raise ShortcutError("The top level of the file is not an object")
	if data.get("format") != FORMAT:
		raise ShortcutError(f"Not a Production Kit shortcut file (format is {data.get('format')!r})")
	if not isinstance(data.get("schema_version"), int) or isinstance(data.get("schema_version"), bool):
		raise ShortcutError("schema_version is missing or not a number")
	if "entries" in data and not isinstance(data["entries"], list):
		raise ShortcutError("entries is not a list")
	return data


def load():
	"""Read the file into the model. Never writes. A file that can't be read leaves the layer in a read-only mode
	where nothing is applied and nothing is ever written (see the recovery dialog)."""
	real = _real_path()
	state.deleted = set()
	state.error = ""
	state.mode = MODE_OK
	state.migrated_from = None
	if not os.path.exists(real):
		state.data = new_data()
		state.exists = False
		state.mtime = None
		state.digest = None
		return state.mode
	state.exists = True
	try:
		with open(real, "rb") as handle:
			raw = handle.read()
		state.mtime = os.stat(real).st_mtime_ns
	except OSError as error:
		state.data = new_data()
		state.mode = MODE_CORRUPT
		state.error = str(error)
		return state.mode
	state.digest = hashlib.sha256(raw).hexdigest()
	try:
		data = _parse(raw)
	except ShortcutError as error:
		state.data = new_data()
		state.mode = MODE_CORRUPT
		state.error = str(error)
		return state.mode
	if data["schema_version"] > SCHEMA_VERSION:
		state.data = _normalize(data)
		state.mode = MODE_NEWER
		state.error = f"Made by a newer Production Kit (shortcut file version {data['schema_version']}). Update the extension to edit shortcuts."
		return state.mode
	if data["schema_version"] < SCHEMA_VERSION:
		state.migrated_from = data["schema_version"]
		data = migrate(data)
	state.data = _normalize(data)
	return state.mode


def file_changed_on_disk():
	"""True when the file was changed (or created, or removed) by something else since it was last loaded or saved"""
	real = _real_path()
	if not os.path.exists(real):
		return state.exists
	try:
		return os.stat(real).st_mtime_ns != state.mtime
	except OSError:
		return False


def _enum_ids(prop):
	return {item.identifier for item in bpy.types.KeyMapItem.bl_rna.properties[prop].enum_items}


def _validate_event(event, label="event"):
	if not isinstance(event, dict):
		return f"{label} is not an object"
	if event.get("type") not in _enum_ids("type"):  # NONE is allowed: an item added in the list that has no key yet
		return f"{label}: unknown key type {event.get('type')!r}"
	if event.get("value") not in _enum_ids("value"):
		return f"{label}: unknown value {event.get('value')!r}"
	if event.get("key_modifier", "NONE") not in _enum_ids("key_modifier"):
		return f"{label}: unknown key modifier {event.get('key_modifier')!r}"
	if event.get("direction", "ANY") not in _enum_ids("direction"):
		return f"{label}: unknown direction {event.get('direction')!r}"
	for modifier in MODIFIERS:
		if event.get(modifier, False) not in (False, True, 0, 1, -1):
			return f"{label}: {modifier} must be true, false or -1"
	for flag in ("any", "repeat"):
		if not isinstance(event.get(flag, False), bool):
			return f"{label}: {flag} must be true or false"
	return ""


def validate_entry(entry):
	"""Returns a description of what's wrong with an entry, or '' when it is usable. Operators that aren't registered
	are not an error here: they are 'unresolved' and retried."""
	if not isinstance(entry, dict):
		return "Entry is not an object"
	if not isinstance(entry.get("id"), str) or not entry["id"]:
		return "Entry has no id"
	if not isinstance(entry.get("enabled", True), bool):
		return "enabled must be true or false"
	keymap = entry.get("keymap")
	if not isinstance(keymap, dict) or not all(isinstance(keymap.get(k), str) and keymap.get(k) for k in ("name", "space_type", "region_type")):
		return "keymap needs a name, space_type and region_type"
	operator = entry.get("operator")
	if not isinstance(operator, str) or operator.count(".") != 1 or not all(operator.split(".")):
		return "operator must look like module.name"
	if not isinstance(entry.get("properties", {}), dict):
		return "properties is not an object"
	problem = _validate_event(entry.get("event"))
	if problem:
		return problem
	platform_events = entry.get("platform_events", {})
	if not isinstance(platform_events, dict):
		return "platform_events is not an object"
	for platform, event in platform_events.items():
		problem = _validate_event(event, f"platform_events.{platform}")
		if problem:
			return problem
	return ""


###########################################################################
# Storage: writing

_replace = os.replace  # tests replace this to simulate a failure between the temporary write and the final replace


def _atomic_write(real, raw):
	temporary = real + ".tmp"
	try:
		os.makedirs(os.path.dirname(real), exist_ok=True)
		with open(temporary, "wb") as handle:
			handle.write(raw)
			handle.flush()
			os.fsync(handle.fileno())
		_replace(temporary, real)
	except OSError as error:
		try:
			os.remove(temporary)
		except OSError:
			pass
		raise ShortcutError(f"Could not write {real}: {error}")


def _backup_names():
	folder = backup_directory()
	if not os.path.isdir(folder):
		return []
	return sorted(name for name in os.listdir(folder) if name.startswith("productionkit_shortcuts-") and name.endswith(".json"))


def backup_current(real=None):
	"""Copy the existing file into the backups folder with a timestamp and keep the newest MAX_BACKUPS. Skipped when
	the content matches the newest backup. Returns the backup path, or None when nothing was copied."""
	real = real or _real_path()
	if not os.path.exists(real):
		return None
	try:
		with open(real, "rb") as handle:
			raw = handle.read()
		names = _backup_names()
		if names:
			with open(os.path.join(backup_directory(), names[-1]), "rb") as handle:
				if handle.read() == raw:
					return None
		os.makedirs(backup_directory(), exist_ok=True)
		name = "productionkit_shortcuts-{}.json".format(datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
		target = os.path.join(backup_directory(), name)
		with open(target, "wb") as handle:
			handle.write(raw)
		for old in _backup_names()[:-MAX_BACKUPS]:
			os.remove(os.path.join(backup_directory(), old))
		return target
	except OSError as error:
		raise ShortcutError(f"Could not back up the shortcut file: {error}")


def list_backups():
	"""Backups that parse, newest first: [{'path', 'name', 'label', 'count'}]"""
	found = []
	for name in reversed(_backup_names()):
		path = os.path.join(backup_directory(), name)
		try:
			with open(path, "rb") as handle:
				data = _parse(handle.read())
		except (OSError, ShortcutError):
			continue
		stamp = name[len("productionkit_shortcuts-"):-len(".json")]
		try:
			label = datetime.strptime(stamp, "%Y%m%d-%H%M%S-%f").strftime("%Y-%m-%d %H:%M")
		except ValueError:
			label = stamp
		count = len(data.get("entries", []))
		found.append({"path": path, "name": name, "label": f"{label} · {count} shortcut{'' if count == 1 else 's'}", "count": count})
	return found


def _merge(disk):
	"""Merge entries changed by another Blender instance into the model, by id (the newest `modified` wins)"""
	mine = state.data["entries"]
	theirs = {e["id"]: e for e in disk.get("entries", []) if isinstance(e, dict) and isinstance(e.get("id"), str)}
	merged, used = [], set()
	for entry in mine:
		identifier = entry.get("id") if isinstance(entry, dict) else None
		other = theirs.get(identifier)
		if other is not None and str(other.get("modified", "")) > str(entry.get("modified", "")):
			entry = other
		if identifier is not None:
			used.add(identifier)
		merged.append(entry)
	for entry in disk.get("entries", []):
		identifier = entry.get("id") if isinstance(entry, dict) else None
		if identifier is None:
			if entry not in merged:
				merged.append(entry)
		elif identifier not in used and identifier not in state.deleted:
			merged.append(entry)
	state.data["entries"] = merged


def save():
	"""Write the model to the file: verified, atomic, with a backup of the previous content. Raises ShortcutError."""
	if not can_write():
		raise ShortcutError(state.error or "The shortcut file is read-only this session")
	real = _real_path()
	if os.path.exists(real):
		try:
			with open(real, "rb") as handle:
				raw = handle.read()
		except OSError as error:
			raise ShortcutError(f"Could not read {real}: {error}")
		if hashlib.sha256(raw).hexdigest() != state.digest:
			# Another Blender instance (or a sync tool) changed the file since it was loaded
			try:
				disk = _parse(raw)
			except ShortcutError as error:
				raise ShortcutError(f"The file changed on disk and can't be read ({error}); nothing was overwritten")
			if disk["schema_version"] > SCHEMA_VERSION:
				raise ShortcutError("The file was changed by a newer Production Kit; nothing was overwritten")
			_merge(disk)
	data = state.data
	data["format"] = FORMAT
	data["schema_version"] = SCHEMA_VERSION
	data["written_by"] = {"extension_version": extension_version(), "blender_version": ".".join(str(v) for v in bpy.app.version), "platform": current_platform()}
	text = serialize(data)
	try:
		if json.loads(text) != data:
			raise ValueError("data changed when converted to JSON")
	except ValueError as error:
		raise ShortcutError(f"Shortcut data can't be written safely: {error}")
	encoded = text.encode("utf-8")
	if os.path.exists(real):
		with open(real, "rb") as handle:
			if handle.read() == encoded:
				state.exists, state.digest, state.mtime = True, hashlib.sha256(encoded).hexdigest(), os.stat(real).st_mtime_ns
				return
		backup_current(real)
		if state.migrated_from is not None:
			shutil.copy2(real, os.path.join(directory(), f"productionkit_shortcuts_v{state.migrated_from}.json"))
			state.migrated_from = None
	_atomic_write(real, encoded)
	state.exists = True
	state.digest = hashlib.sha256(encoded).hexdigest()
	state.mtime = os.stat(real).st_mtime_ns
	state.sync_error = ""


def edit(change):
	"""Run change(data), save, then reapply the layer and refresh conflicts. A failed save leaves the model as it was."""
	if not can_write():
		raise ShortcutError(state.error or "The shortcut file is read-only this session")
	sync_from_items()  # keys typed into the list but not saved yet would be lost by the rebuild
	snapshot, deleted = copy.deepcopy(state.data), set(state.deleted)
	try:
		result = change(state.data)
		save()
	except Exception:
		state.data, state.deleted = snapshot, deleted
		raise
	apply()
	refresh_conflicts()
	return result


def restore_backup(path):
	"""Replace the file with a backup. A damaged file is renamed (never deleted) and its new name returned."""
	real = _real_path()
	try:
		with open(path, "rb") as handle:
			raw = handle.read()
	except OSError as error:
		raise ShortcutError(f"Could not read the backup: {error}")
	_parse(raw)
	moved = None
	if os.path.exists(real):
		if state.mode == MODE_CORRUPT:
			moved = os.path.join(os.path.dirname(real), "productionkit_shortcuts.damaged-{}.json".format(datetime.now().strftime("%Y%m%d-%H%M%S")))
			try:
				os.rename(real, moved)
			except OSError as error:
				raise ShortcutError(f"Could not move the damaged file aside: {error}")
		else:
			backup_current(real)
	_atomic_write(real, raw)
	load()
	apply()
	refresh_conflicts()
	return moved


def skip_this_session():
	"""'Continue without custom shortcuts this session': apply nothing and leave the file untouched"""
	state.mode = MODE_SKIPPED
	state.error = state.error or "The shortcut layer is switched off for this session"
	remove_all()
	state.status = {}
	state.conflicts = {}


###########################################################################
# Model edits

def current_label(operator, fallback=""):
	rna = operator_rna(operator)
	return rna.name if rna is not None and rna.name else (fallback or operator)


def _path_label(data_path):
	"""'space_data.overlay.show_wireframes' → 'Show Wireframes', 'object.lock_location[1]' → 'Lock Location 2'"""
	path, index = data_path, ""
	if path.endswith("]") and "[" in path:
		head, _, inner = path.rpartition("[")
		if inner[:-1].isdigit():
			path, index = head, " " + str(int(inner[:-1]) + 1)
	name = path.rpartition(".")[2].strip('[]"\'')
	return name.replace("_", " ").title() + index


def command_label(operator, properties=None):
	"""A display name that says what the shortcut does: 'View Menu', 'Toggle Show Wireframes', else the operator's name"""
	properties = properties if isinstance(properties, dict) else {}
	name = properties.get("name")
	for command, noun in UI_COMMANDS.values():
		if operator == command and isinstance(name, str) and name:
			return "{} {}".format(getattr(getattr(bpy.types, name, None), "bl_label", "") or name, noun)
	data_path = properties.get("data_path")
	if operator in CONTEXT_COMMANDS and isinstance(data_path, str) and data_path:
		return CONTEXT_COMMANDS[operator].format(_path_label(data_path))
	return current_label(operator)


def make_entry(keymap, operator, properties, event, label=""):
	"""keymap is (name, space_type, region_type)"""
	now = _now()
	return {
		"id": str(uuid.uuid4()),
		"enabled": True,
		"keymap": {"name": keymap[0], "space_type": keymap[1], "region_type": keymap[2]},
		"operator": operator,
		"properties": properties or {},
		"event": normalize_event(event),
		"recorded_on": current_platform(),
		"platform_events": {},
		"label": label or command_label(operator, properties),
		"note": "",
		"created": now,
		"modified": now,
	}


def set_entry_event(entry, event):
	"""Editing on the platform the entry was recorded on replaces `event`. Editing anywhere else writes an override
	for that platform and leaves `event` alone, so reassigning on Linux never changes the macOS shortcut."""
	platform = current_platform()
	event = normalize_event(event)
	recorded = entry.get("recorded_on") or platform
	entry["recorded_on"] = recorded
	if recorded == platform:
		entry["event"] = event
		entry.get("platform_events", {}).pop(platform, None)
	else:
		entry.setdefault("platform_events", {})[platform] = event
	entry["modified"] = _now()


def remove_entry_data(data, key):
	for index, entry in enumerate(data["entries"]):
		if entry_key(entry, index) == key:
			if isinstance(entry, dict) and isinstance(entry.get("id"), str):
				state.deleted.add(entry["id"])
			del data["entries"][index]
			return True
	return False


###########################################################################
# Events

def normalize_event(event):
	out = dict(EVENT_DEFAULTS)
	out.update({k: v for k, v in event.items() if k in EVENT_DEFAULTS})
	for modifier in MODIFIERS:
		out[modifier] = -1 if out[modifier] == -1 else bool(out[modifier])
	out["any"], out["repeat"] = bool(out["any"]), bool(out["repeat"])
	return out


def event_from_kmi(kmi):
	event = {"type": kmi.type, "value": kmi.value, "any": bool(kmi.any), "key_modifier": kmi.key_modifier,
		"repeat": bool(kmi.repeat), "direction": kmi.direction}
	for modifier in MODIFIERS:
		event[modifier] = -1 if getattr(kmi, modifier) == -1 else bool(getattr(kmi, modifier))
	return normalize_event(event)


def event_from_blender_event(event):
	"""A recorded window-manager event (key or mouse button press) as an entry event"""
	return normalize_event({
		"type": event.type, "value": "PRESS", "shift": event.shift, "ctrl": event.ctrl, "alt": event.alt,
		"oskey": event.oskey, "hyper": getattr(event, "hyper", False),
	})


def _kmi_event_tuple(kmi):
	return (kmi.type, kmi.value, kmi.any, kmi.key_modifier, kmi.direction,
		kmi.shift, kmi.ctrl, kmi.alt, kmi.oskey, kmi.hyper)


_key_names = {}


def key_name(identifier):
	if not _key_names:
		for item in bpy.types.KeyMapItem.bl_rna.properties["type"].enum_items:
			_key_names[item.identifier] = item.name
	return _key_names.get(identifier, identifier)


def event_text(event, platform=None):
	"""Readable shortcut, for example 'Ctrl Alt G' (Cmd on macOS, Super on Linux, Win on Windows for oskey)"""
	if event.get("type") == "NONE":
		return "Not set"
	platform = platform or current_platform()
	oskey = {"darwin": "Cmd", "win32": "Win"}.get(platform, "Super")
	names = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "oskey": oskey, "hyper": "Hyper"}
	parts = ["Any"] if event.get("any") else []
	if not event.get("any"):
		parts += [names[m] + ("*" if event.get(m) == -1 else "") for m in ("ctrl", "alt", "shift", "oskey", "hyper") if event.get(m)]
	if event.get("key_modifier", "NONE") != "NONE":
		parts.append(key_name(event["key_modifier"]) + " +")
	parts.append(key_name(event.get("type", "NONE")))
	text = " ".join(parts)
	value = event.get("value", "PRESS")
	if value != "PRESS":
		text += " ({})".format(value.replace("_", " ").title())
	if event.get("direction", "ANY") != "ANY":
		text += " " + event["direction"].replace("_", " ").title()
	return text


def effective_event(entry, data=None):
	"""The event to apply on this platform and a note about how it was chosen ('' when there's nothing to say):
	1. an override assigned on this platform, 2. the recorded event when it was recorded here, 3. the recorded event
	passed through the user's rule for the pair of platforms, 4. the recorded event unchanged, with a note."""
	data = state.data if data is None else data
	platform = current_platform()
	override = entry.get("platform_events", {}).get(platform)
	if isinstance(override, dict):
		return normalize_event(override), ""
	event = normalize_event(entry["event"])
	recorded = entry.get("recorded_on") or platform
	if recorded == platform:
		return event, ""
	rule = get_rule(data, recorded, platform)
	if rule is not None:
		return translate_event(event, rule), ""
	return event, f"Recorded on {platform_name(recorded)}. No rule for {platform_name(recorded)} → {platform_name(platform)}."


###########################################################################
# Operator properties

def operator_rna(idname):
	"""The operator's RNA type, or None when it isn't registered (yet)"""
	module, _, name = idname.partition(".")
	try:
		return getattr(getattr(bpy.ops, module), name).get_rna_type()
	except (AttributeError, KeyError, TypeError):
		return None


def operator_idname(properties):
	"""'object.shade_smooth' for the OperatorProperties of a button (identifier OBJECT_OT_shade_smooth)"""
	module, _, name = properties.bl_rna.identifier.partition("_OT_")
	return f"{module.lower()}.{name}" if name else ""


def _short_float(value):
	from struct import pack, unpack
	exact = unpack("f", pack("f", value))[0]
	for digits in range(1, 10):
		candidate = round(value, digits)
		if unpack("f", pack("f", candidate))[0] == exact:
			return candidate
	return value


def _to_json_value(value):
	if isinstance(value, bool) or isinstance(value, (int, str)):
		return value
	if isinstance(value, float):
		return _short_float(value)
	if isinstance(value, set):
		return {"$set": sorted(value)}
	if hasattr(value, "__len__"):
		return [_to_json_value(item) for item in value]
	return str(value)


def properties_to_json(properties):
	"""The explicitly set operator properties as JSON-safe data (nested groups as objects, sets as {"$set": [...]})"""
	out = {}
	if properties is None:
		return out
	for name in properties.bl_rna.properties.keys():
		if name == "rna_type":
			continue
		value = getattr(properties, name)
		if isinstance(value, bpy.types.OperatorProperties):
			nested = properties_to_json(value)
			if nested:
				out[name] = nested
		elif properties.is_property_set(name):
			out[name] = _to_json_value(value)
	return out


def _from_json_value(value):
	if isinstance(value, dict) and set(value) == {"$set"}:
		return set(value["$set"])
	if isinstance(value, list):
		return tuple(_from_json_value(item) for item in value)
	return value


def _layout(properties, data, warnings, path=""):
	"""JSON → the layout bl_keymap_utils.io expects: a list of (name, value), nested groups as lists, arrays as tuples"""
	known = properties.bl_rna.properties
	out = []
	for name, value in data.items():
		if name not in known or name == "rna_type":
			warnings.append(f"Unknown property {path}{name}")
		elif isinstance(value, dict) and set(value) != {"$set"}:
			nested = getattr(properties, name, None)
			if isinstance(nested, bpy.types.OperatorProperties):
				out.append((name, _layout(nested, value, warnings, f"{path}{name}.")))
			else:
				warnings.append(f"{path}{name} is not a property group")
		else:
			out.append((name, _from_json_value(value)))
	return out


def _init_properties(properties, layout):
	"""All use of bl_keymap_utils.io is in this one place, so an API change touches one function"""
	try:
		from bl_keymap_utils.io import _init_properties_from_data
	except ImportError:
		_init_properties_from_data = None
	if _init_properties_from_data is not None:
		_init_properties_from_data(properties, layout)
		return
	for name, value in layout:
		if isinstance(value, list):
			properties.property_unset(name)
			_init_properties(getattr(properties, name), value)
		else:
			try:
				setattr(properties, name, value)
			except (AttributeError, TypeError, ValueError):
				pass


def _json_matches(wanted, actual):
	"""Everything in `wanted` is present in `actual` (after reading the values back from Blender)"""
	if isinstance(wanted, dict) and isinstance(actual, dict):
		return all(key in actual and _json_matches(value, actual[key]) for key, value in wanted.items())
	return wanted == actual


def apply_properties(properties, data):
	"""Set operator properties from JSON data. Returns the warnings for anything that could not be set."""
	warnings = []
	_init_properties(properties, _layout(properties, data, warnings))
	result = properties_to_json(properties)
	for name, value in data.items():
		if name in result and not _json_matches(value, result[name]):
			warnings.append(f"Could not set {name} to {value!r}")
		elif name not in result and not any(w.endswith(name) for w in warnings):
			warnings.append(f"Could not set {name}")
	return warnings


###########################################################################
# Applying the layer to keyconfigs.addon

def _keyconfigs():
	return bpy.context.window_manager.keyconfigs


def find_keymap(name):
	"""The user (else default) keymap of this name, or None"""
	kcs = _keyconfigs()
	for kc in (kcs.user, kcs.default):
		if kc is not None:
			km = kc.keymaps.get(name)
			if km is not None:
				return km
	return None


def keymap_spec(name):
	"""(name, space_type, region_type) from the live keyconfig, falling back to a small table"""
	km = find_keymap(name)
	if km is not None:
		return (name, km.space_type, km.region_type)
	space, region = KEYMAP_SPECS.get(name, ("EMPTY", "WINDOW"))
	return (name, space, region)


def guess_keymap(operator, context=None):
	"""The keymap Blender's own Assign Shortcut would pick for an operator"""
	for prefix, name in KEYMAP_PREFIXES.items():
		if operator.startswith(prefix):
			return keymap_spec(name)
	space = getattr(getattr(context, "space_data", None), "type", None) if context else None
	return keymap_spec(SPACE_KEYMAPS.get(space, "Window"))


def selectable_keymaps():
	"""Names of the keymaps a shortcut can be put in: no modal or tool keymaps"""
	kc = _keyconfigs().user
	return sorted(km.name for km in kc.keymaps if not km.is_modal and " Tool:" not in km.name and "(fallback)" not in km.name)


def space_keymap(space_type):
	return keymap_spec(SPACE_KEYMAPS.get(space_type, "Window"))


def guess_ui_keymap(idname, space_type=None):
	"""The keymap for a menu, panel or asset shelf shortcut: its editor (from the panel's space or the name's prefix), else Window"""
	if space_type not in SPACE_KEYMAPS:
		space_type = next((space for prefix, space in UI_PREFIX_SPACES.items() if idname.startswith(prefix)), None)
	return space_keymap(space_type)


###########################################################################
# Commands for property buttons, menus, panels and asset shelves
#
# Blender's own Assign Shortcut binds a checkbox to wm.context_toggle and a dropdown to wm.context_menu_enum, with a
# data path relative to the context (space_data.overlay.show_wireframes). Python gets the button's struct and property
# but no such path, so it is rebuilt here: the struct is matched against context members by its owning ID and its path
# from that ID, or by pointer identity for data that has no ID (preferences).

def _getattr_path(context, path):
	value = context
	for part in path.split("."):
		value = getattr(value, part, None)
		if value is None:
			return None
	return value


def _id_path(struct):
	"""(owning ID, path from it) or (None, None) when the struct has no ID or no path from it"""
	try:
		owner = struct.id_data
	except (AttributeError, ReferenceError):
		return None, None
	if owner is None:
		return None, None
	if isinstance(struct, bpy.types.ID):
		return owner, ""
	try:
		return owner, struct.path_from_id()
	except (ValueError, TypeError, AttributeError):
		return None, None


def _same(a, b):
	"""Nested structs can share their parent's data (Preferences.view, SpaceView3D.overlay), so the type must match too"""
	try:
		return a is not None and b is not None and a.as_pointer() == b.as_pointer() and a.bl_rna.identifier == b.bl_rna.identifier
	except (AttributeError, ReferenceError):
		return False


def _context_roots(context):
	"""[(data path, struct)] for every context member a property's data path can start from"""
	roots = []
	for name in CONTEXT_ROOTS:
		try:
			value = getattr(context, name, None)
		except Exception:
			value = None
		if isinstance(value, bpy.types.bpy_struct):
			roots.append((name, value))
	for name in PAINT_SETTINGS:
		brush = _getattr_path(context, f"tool_settings.{name}.brush")
		if isinstance(brush, bpy.types.ID):
			roots.append((f"tool_settings.{name}.brush", brush))
	for parent in CONTEXT_ID_PARENTS:
		struct = next((value for name, value in roots if name == parent), None)
		if struct is None:
			continue
		for prop in struct.bl_rna.properties:
			if prop.type != 'POINTER' or prop.identifier == "rna_type":
				continue
			try:
				value = getattr(struct, prop.identifier)
			except Exception:
				continue
			if isinstance(value, bpy.types.ID):
				roots.append((f"{parent}.{prop.identifier}", value))
	return roots


def _find_pointer(struct, target, path, depth):
	"""Search the pointer properties under a struct that has no ID (preferences) for the target struct"""
	if depth <= 0:
		return None
	for prop in struct.bl_rna.properties:
		if prop.type != 'POINTER' or prop.identifier == "rna_type":
			continue
		try:
			value = getattr(struct, prop.identifier)
		except Exception:
			continue
		if not isinstance(value, bpy.types.bpy_struct) or isinstance(value, bpy.types.ID):
			continue
		child = f"{path}.{prop.identifier}"
		if _same(value, target):
			return child
		found = _find_pointer(value, target, child, depth - 1)
		if found:
			return found
	return None


def context_struct_path(context, struct):
	"""The context-relative data path of a struct (for example 'space_data.overlay'), or None when the context can't reach it"""
	owner, own_path = _id_path(struct)
	best, best_score = None, -1
	for name, root in _context_roots(context):
		if _same(root, struct):
			return name
		if owner is None:
			continue
		root_owner, root_path = _id_path(root)
		if not _same(root_owner, owner) or root_path is None:
			continue
		if root_path and not (own_path.startswith(root_path) and own_path[len(root_path):len(root_path) + 1] in (".", "[")):
			continue
		if len(root_path) > best_score:
			rest = own_path[len(root_path):]
			best, best_score = name + ("" if not rest else rest if rest.startswith("[") else "." + rest.lstrip(".")), len(root_path)
	if best is not None:
		return best
	if owner is None:
		preferences = getattr(context, "preferences", None)
		if preferences is not None:
			if _same(preferences, struct):
				return "preferences"
			for addon in preferences.addons:
				addon_preferences = addon.preferences
				if addon_preferences is None:
					continue
				path = 'preferences.addons["{}"].preferences'.format(addon.module.replace("\\", "\\\\").replace('"', '\\"'))
				if _same(addon_preferences, struct):
					return path
				found = _find_pointer(addon_preferences, struct, path, 2)
				if found:
					return found
			return _find_pointer(preferences, struct, "preferences", 3)
	return None


def context_data_path(context, struct, prop):
	"""The context-relative data path of a property, or None"""
	path = context_struct_path(context, struct)
	if path is None:
		return None
	if prop.identifier in struct.bl_rna.properties:
		return f"{path}.{prop.identifier}"
	return '{}["{}"]'.format(path, prop.identifier.replace("\\", "\\\\").replace('"', '\\"'))  # a custom property


def element_names(prop):
	"""Display names for the items of an array property: X Y Z, R G B A, W X Y Z, else 1 2 3. Three-item arrays without
	a subtype (lock_location, lock_rotation, lock_scale) are axes too."""
	length = prop.array_length
	if prop.subtype == 'NONE' and length == 3:
		return list("XYZ")
	if prop.subtype in {'COLOR', 'COLOR_GAMMA'} and length <= 4:
		return list("RGBA"[:length])
	if prop.subtype in {'QUATERNION', 'AXISANGLE'} and length == 4:
		return list("WXYZ")
	if prop.subtype in {'XYZ', 'XYZ_LENGTH', 'TRANSLATION', 'EULER', 'DIRECTION', 'VELOCITY', 'ACCELERATION', 'COORDINATES'} and length <= 4:
		return list("XYZW"[:length])
	return [str(index + 1) for index in range(length)]


def property_targets(context, struct, prop):
	"""The shortcuts a property button can have, like Blender's own Assign Shortcut: a checkbox toggles, a dropdown opens
	as a menu (also offered as a pie menu and as a cycle). Returns (targets, problem): each target is a dict with
	'operator', 'properties', 'label', 'variant' (shown after the menu item, '' for the main one) and 'keymap'. `problem`
	explains why a supported button can't have a shortcut. Other property types return ([], '') like Blender."""
	if prop is None or struct is None or prop.type not in {'BOOLEAN', 'ENUM'} or prop.is_readonly:
		return [], ""
	path = context_data_path(context, struct, prop)
	if path is None:
		return [], "No layer shortcut: this setting can't be reached from the editor"
	space = getattr(getattr(context, "space_data", None), "type", None)
	keymap = space_keymap(space)[0] if path.startswith("space_data") else "Window"
	name = prop.name or prop.identifier.replace("_", " ").title()

	def target(operator, properties, variant=""):
		return {"operator": operator, "properties": properties, "variant": variant, "keymap": keymap,
			"label": CONTEXT_COMMANDS[operator].format(name + (f" {variant}" if variant and operator == "wm.context_toggle" else ""))}

	if prop.type == 'BOOLEAN':
		if not prop.is_array:
			return [target("wm.context_toggle", {"data_path": path})], ""
		if prop.array_length > MAX_ARRAY_ITEMS:
			return [], f"No layer shortcut: {prop.array_length} items are too many to list"
		return [target("wm.context_toggle", {"data_path": f"{path}[{index}]"}, element)
			for index, element in enumerate(element_names(prop))], ""
	targets = [target("wm.context_menu_enum", {"data_path": path})]
	if not prop.is_enum_flag:
		targets += [target("wm.context_pie_enum", {"data_path": path}, "Pie Menu"),
			target("wm.context_cycle_enum", {"data_path": path}, "Cycle")]
	return targets, ""


def ui_command(kind, idname):
	"""(operator, properties) that opens a menu, pie menu, panel or asset shelf"""
	return UI_COMMANDS[kind][0], {"name": idname}


def ui_types():
	"""[(kind, idname, label, space type)] for every registered menu, pie menu (menus named *_pie), top-level panel and asset shelf"""
	found = []
	for name in dir(bpy.types):
		cls = getattr(bpy.types, name, None)
		if not isinstance(cls, type):
			continue
		label = getattr(cls, "bl_label", "") or name
		if issubclass(cls, bpy.types.Menu) and cls is not bpy.types.Menu:
			found.append(("MENU", name, label, None))
			if "_pie" in name.lower():
				found.append(("PIE", name, label, None))
		elif issubclass(cls, bpy.types.Panel) and cls is not bpy.types.Panel and not getattr(cls, "bl_parent_id", ""):
			found.append(("PANEL", name, label, getattr(cls, "bl_space_type", None)))
		elif issubclass(cls, bpy.types.AssetShelf) and cls is not bpy.types.AssetShelf:
			found.append(("SHELF", name, label, getattr(cls, "bl_space_type", None)))
	return found


def remove_all():
	"""Remove exactly the items that were added to keyconfigs.addon"""
	for km, kmi, _key in state.applied:
		try:
			km.keymap_items.remove(kmi)
		except (ReferenceError, RuntimeError, TypeError):
			pass
	state.applied.clear()


def unresolved_count():
	return sum(1 for status in state.status.values() if status.get("unresolved"))


def apply():
	"""Rebuild the layer from the model: validate every entry (kept and listed even when invalid), then add the items
	for the enabled, valid ones to keyconfigs.addon. A full rebuild is cheaper and safer than diffing."""
	for _km, kmi, key in state.applied:
		try:
			(state.expand.add if kmi.show_expanded else state.expand.discard)(key)
		except ReferenceError:
			pass
	remove_all()
	state.status = {}
	state.snapshots = {}
	kc = _keyconfigs().addon
	active = state.mode == MODE_OK and state.data.get("enabled", True) and kc is not None
	have_keymaps = bool(_keyconfigs().default and len(_keyconfigs().default.keymaps))
	for index, entry in enumerate(entries()):
		key = entry_key(entry, index)
		status = state.status[key] = {"invalid": "", "unresolved": "", "warnings": [], "note": ""}
		problem = validate_entry(entry)
		if problem:
			status["invalid"] = problem
			continue
		event, status["note"] = effective_event(entry)
		spec = entry["keymap"]
		existing = find_keymap(spec["name"])
		if existing is not None and (existing.space_type, existing.region_type) != (spec["space_type"], spec["region_type"]):
			status["invalid"] = "keymap {!r} is {}/{} in Blender, not {}/{}".format(
				spec["name"], existing.space_type, existing.region_type, spec["space_type"], spec["region_type"])
			continue
		if operator_rna(entry["operator"]) is None:
			status["unresolved"] = "Operator not available"
		elif existing is None and have_keymaps:
			status["unresolved"] = "Keymap not available"
		if not active or not entry.get("enabled", True) or status["unresolved"]:
			continue
		try:
			km = kc.keymaps.new(spec["name"], space_type=spec["space_type"], region_type=spec["region_type"])
			kmi = km.keymap_items.new(entry["operator"], event["type"], event["value"], any=event["any"],
				shift=event["shift"], ctrl=event["ctrl"], alt=event["alt"], oskey=event["oskey"], hyper=event["hyper"],
				key_modifier=event["key_modifier"], direction=event["direction"], repeat=event["repeat"])
		except (RuntimeError, TypeError, ValueError) as error:
			status["invalid"] = f"Blender refused the item: {error}"
			continue
		state.applied.append((km, kmi, key))
		kmi.show_expanded = key in state.expand
		properties = entry.get("properties") or {}
		if properties:
			if kmi.properties is None:
				status["unresolved"] = "Operator not available"
			else:
				status["warnings"] = apply_properties(kmi.properties, properties)
		state.snapshots[key] = properties_to_json(kmi.properties)
	if kc is not None:
		_keyconfigs().update()


###########################################################################
# In-place edits
#
# The preferences list draws the layer's own keymap items with Blender's key field and property editor (the same widgets
# as Preferences > Keymap), so an edit changes the item directly. These functions copy such edits back into the model
# and the file. Drawing only detects a difference; a timer does the saving.

def _item_changes():
	"""[(key, entry, event or None, properties or None)] for items whose key or operator properties differ from the model"""
	by_key = {entry_key(entry, index): entry for index, entry in enumerate(entries()) if isinstance(entry, dict)}
	changes = []
	for _km, kmi, key in state.applied:
		entry = by_key.get(key)
		if entry is None:
			continue
		try:
			event = event_from_kmi(kmi)
			changed_properties = None
			if kmi.show_expanded and kmi.properties is not None:  # operator properties can only be edited while open
				current = properties_to_json(kmi.properties)
				if current != state.snapshots.get(key, current):
					changed_properties = current
		except ReferenceError:
			continue
		changed_event = event if event != effective_event(entry)[0] else None
		if changed_event is not None or changed_properties is not None:
			changes.append((key, entry, changed_event, changed_properties))
	return changes


def items_changed():
	return state.mode == MODE_OK and bool(_item_changes())


def sync_from_items():
	"""Copy in-place edits into the model without writing. Returns the changes that were copied."""
	if state.mode != MODE_OK:
		return []
	changes = _item_changes()
	for key, entry, event, properties in changes:
		if event is not None:
			set_entry_event(entry, event)
		if properties is not None:
			# Properties this Blender couldn't apply (and so can't show) are kept as they were
			old = entry.get("properties") or {}
			applied = state.snapshots.get(key, {})
			entry["properties"] = {**{k: v for k, v in old.items() if k not in applied}, **properties}
			entry["modified"] = _now()
			state.snapshots[key] = properties
	return changes


def flush_items():
	"""Save in-place edits. A failed save is kept in state.sync_error (shown in the preferences) and retried by the next edit."""
	changes = sync_from_items()
	if not changes:
		return False
	try:
		save()
	except Exception as error:
		state.sync_error = f"Could not save the shortcut file: {error}"
		print("Production Kit: " + state.sync_error)
	if any(change[2] is not None for change in changes):
		_keyconfigs().update()
		refresh_conflicts()
	try:
		for window in bpy.context.window_manager.windows:
			for area in window.screen.areas:
				area.tag_redraw()
	except (AttributeError, ReferenceError):
		pass
	return True


def _sync_timer():
	try:
		flush_items()
	except Exception as error:
		print(f"Production Kit: could not save a shortcut edit: {error}")
	return None


def request_sync():
	"""Called while drawing, where nothing may be written: the timer saves right after the draw"""
	if not bpy.app.timers.is_registered(_sync_timer):
		bpy.app.timers.register(_sync_timer, first_interval=0.0)


def applied_items():
	"""entry key → the keymap item applied for it"""
	return {key: kmi for _km, kmi, key in state.applied}


###########################################################################
# Conflicts

def events_overlap(a, b):
	"""Whether two events can fire for the same input. `any` and -1 modifiers are wildcards, and PRESS, CLICK and
	CLICK_DRAG on the same key count as the same shortcut."""
	if a["type"] != b["type"]:
		return False
	pressed = ("PRESS", "CLICK", "CLICK_DRAG")
	if a["value"] != b["value"] and "ANY" not in (a["value"], b["value"]) and not (a["value"] in pressed and b["value"] in pressed):
		return False
	if a["key_modifier"] != b["key_modifier"]:
		return False
	if not (a["any"] or b["any"]):
		for modifier in MODIFIERS:
			if -1 not in (a[modifier], b[modifier]) and bool(a[modifier]) != bool(b[modifier]):
				return False
	if a["value"] == b["value"] == "CLICK_DRAG" and "ANY" not in (a["direction"], b["direction"]) and a["direction"] != b["direction"]:
		return False
	return True


def _keymap_rank(name, space_type):
	if name in MODE_KEYMAPS:
		return 3
	return 2 if space_type != 'EMPTY' else 1


def _keymap_contexts(name, space_type):
	"""Editor types a keymap is active in; None means everywhere"""
	if name in MODE_KEYMAPS:
		return {'VIEW_3D'}
	return {space_type} if space_type != 'EMPTY' else None


def _blocks(blocking, entry_keymap):
	"""A keymap blocks an entry's keymap when it is checked first and is active in the same editor"""
	name, space = blocking.name, blocking.space_type
	if " Tool" in name or "(fallback)" in name or "Gizmo" in name:
		return False
	if _keymap_rank(name, space) <= _keymap_rank(entry_keymap["name"], entry_keymap["space_type"]):
		return False
	here, there = _keymap_contexts(name, space), _keymap_contexts(entry_keymap["name"], entry_keymap["space_type"])
	return here is None or there is None or bool(here & there)


def _item_label(kmi):
	return kmi.name or kmi.idname


def _own_signatures():
	return {(km.name, kmi.idname, _kmi_event_tuple(kmi)) for km, kmi, _key in state.applied}


def _index_keyconfig(keyconfig, own):
	"""type → [(keymap, item)] for every active, non-modal item that isn't one of ours"""
	index = {}
	for km in keyconfig.keymaps:
		if km.is_modal:
			continue
		for kmi in km.keymap_items:
			if kmi.active and kmi.map_type != 'TEXTINPUT' and (km.name, kmi.idname, _kmi_event_tuple(kmi)) not in own:
				index.setdefault(kmi.type, []).append((km, kmi))
	return index


def entry_conflicts(entry, event, index, others):
	"""[(kind, text)] for one entry. `others` is [(entry, event)] for the other enabled entries in the layer."""
	if event["type"] == "NONE":
		return []  # no key yet
	found, blocked = [], []
	spec = entry["keymap"]
	for km, kmi in index.get(event["type"], ()):
		if not events_overlap(event, event_from_kmi(kmi)):
			continue
		if km.name == spec["name"]:
			found.append(("overrides", "Overrides {} ({}) in {}.".format(_item_label(kmi), event_text(event_from_kmi(kmi)), km.name)))
		elif _blocks(km, spec):
			blocked.append("{}: {} ({})".format(km.name, _item_label(kmi), event_text(event_from_kmi(kmi))))
	if blocked:
		# One line, however many editors bind the key (a Window shortcut can be blocked in all of them)
		shown = "; ".join(blocked[:BLOCKED_SHOWN]) + (f"; and {len(blocked) - BLOCKED_SHOWN} more" if len(blocked) > BLOCKED_SHOWN else "")
		found.append(("blocked", f"Blocked in {shown}."))
	for other, other_event in others:
		if other["keymap"]["name"] == spec["name"] and events_overlap(event, other_event):
			found.append(("duplicate", "Same shortcut as {} ({}): only one wins.".format(other.get("label") or other["operator"], event_text(other_event))))
	return found


def _layer_events(skip_id=None):
	"""[(entry, event)] for the valid, enabled entries"""
	out = []
	for entry in entries():
		if entry.get("id") != skip_id and not validate_entry(entry) and entry.get("enabled", True):
			out.append((entry, effective_event(entry)[0]))
	return out


def refresh_conflicts(keyconfig=None):
	"""Recompute every entry's conflicts against keyconfigs.user (or the given keyconfig). Only done after an apply, a
	reload or a keyconfig change, never on a redraw."""
	state.conflicts = {}
	if state.mode != MODE_OK or not state.data.get("enabled", True):
		return
	keyconfig = keyconfig or _keyconfigs().user
	if keyconfig is None:
		return
	index = _index_keyconfig(keyconfig, _own_signatures())
	layer = _layer_events()
	for entry_index, entry in enumerate(entries()):
		if validate_entry(entry) or not entry.get("enabled", True):
			continue
		key = entry_key(entry, entry_index)
		event = effective_event(entry)[0]
		others = [pair for pair in layer if pair[0] is not entry]
		conflicts = entry_conflicts(entry, event, index, others)
		if conflicts:
			state.conflicts[key] = conflicts


def preview_conflicts(keymap, event, skip_id=None, keyconfig=None):
	"""Conflicts a shortcut would have before it is saved, for the capture popup. keymap is (name, space_type, region_type)."""
	keyconfig = keyconfig or _keyconfigs().user
	if keyconfig is None:
		return []
	entry = {"keymap": {"name": keymap[0], "space_type": keymap[1], "region_type": keymap[2]}, "operator": "", "label": ""}
	index = _index_keyconfig(keyconfig, _own_signatures())
	return entry_conflicts(entry, normalize_event(event), index, _layer_events(skip_id))


def entry_info(key):
	"""Everything worth saying about an entry, one line each (the icon's tooltip). Empty when it has no issues."""
	status = state.status.get(key, {})
	lines = []
	if status.get("invalid"):
		lines.append("Invalid entry, skipped: " + status["invalid"])
	if status.get("unresolved"):
		lines.append(status["unresolved"] + ". Kept in the file and retried.")
	lines += status.get("warnings", [])
	lines += [text for _kind, text in state.conflicts.get(key, ())]
	if status.get("note"):
		lines.append(status["note"])
	return "\n".join(lines)


def entry_icon(key):
	"""Status icon for an entry: CANCEL (invalid or unavailable), ERROR (conflicts), INFO (platform note) or ''"""
	status = state.status.get(key, {})
	if status.get("invalid") or status.get("unresolved"):
		return 'CANCEL'
	if state.conflicts.get(key) or status.get("warnings"):
		return 'ERROR'
	if status.get("note"):
		return 'INFO'
	return ''


def conflict_count():
	return len(state.conflicts)


###########################################################################
# Lifecycle

def _startup_timer():
	"""One second after registration, once other add-ons have registered their operators and a window exists: retry
	unresolved entries, refresh conflicts, and show the recovery dialog for a damaged file."""
	try:
		if state.mode == MODE_CORRUPT and not state.recovery_shown:
			windows = bpy.context.window_manager.windows
			if bpy.app.background or not len(windows):
				state.recovery_shown = True
				print("Production Kit: the shortcut file can't be read, no shortcuts applied: " + file_path())
			else:
				state.recovery_shown = True
				with bpy.context.temp_override(window=windows[0]):
					bpy.ops.productionkit.shortcut_layer_recovery('INVOKE_DEFAULT')
		elif state.mode == MODE_OK:
			if unresolved_count():
				apply()
			refresh_conflicts()
	except Exception as error:
		print(f"Production Kit: shortcut layer startup check failed: {error}")
	state.timer_attempts += 1
	if state.mode == MODE_OK and unresolved_count() and state.timer_attempts < 3:
		return 5.0
	return None


def register():
	try:
		load()
		apply()
		refresh_conflicts()
	except Exception as error:
		print(f"Production Kit: could not load the shortcut layer: {error}")
	state.timer_attempts = 0
	state.recovery_shown = False
	bpy.app.timers.register(_startup_timer, first_interval=1.0)


def unregister():
	"""Remove the layer's items. Never writes or deletes the file."""
	for timer in (_startup_timer, _sync_timer):
		if bpy.app.timers.is_registered(timer):
			bpy.app.timers.unregister(timer)
	remove_all()
	kc = _keyconfigs().addon
	if kc is not None:
		_keyconfigs().update()
	state.reset()
