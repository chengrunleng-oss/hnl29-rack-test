# name = "extra"


def get_loc_hardware(name):
    if name == "hnl29":
        from .hnl_29_loc_hardware import loc_hardware
        # local_hardware = loc_hardware
    else:
        # from .hnl_29_loc_hardware import loc_hardware
        # main = loc_hardware
        from .extra_loc_hardware import loc_hardware
        extra = loc_hardware
        # loc_hardware = merge_dicts(main, extra)

    return loc_hardware


def merge_dicts(dict1, dict2):
    merged = dict1.copy()
    for key, value in dict2.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = merge_dicts(merged[key], value)
        else:
            merged[key] = value
    return merged

# loc_hardware = get_loc_hardware(name)