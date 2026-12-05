"""Versioned project envelope; legacy 2D and voxel payloads remain readable."""
VERSION = 1
VERSION_KEY = "format_version"
TYPE_KEY = "project_type"


def project_type(data):
    if not isinstance(data, dict):
        raise ValueError("Expected project JSON object")
    version = data.get(VERSION_KEY, 0)
    if type(version) is not int or not 0 <= version <= VERSION:
        raise ValueError("Unsupported project format version")
    legacy = "3D" if (data.get("mode") == "voxel" or
                      ("layers" in data and isinstance(data.get("size"), list)
                       and len(data["size"]) == 3)) else "2D"
    kind = data.get(TYPE_KEY, legacy)
    if kind not in ("2D", "3D") or kind != legacy:
        raise ValueError("Invalid or conflicting project type")
    return kind


def versioned(data, kind):
    """Copy the envelope without discarding unknown fields."""
    if project_type(data) != kind:
        raise ValueError("Incorrect project type")
    return {**data, VERSION_KEY: VERSION, TYPE_KEY: kind}
