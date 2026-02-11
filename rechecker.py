#!/usr/bin/env python3
import os
import sys
import re
import yaml

master = os.path.dirname(__file__)
nodus_client = "/home/scratch.oshitole_vlsi/hw/client_nodus_02"
nvtools_dqa = os.path.join(nodus_client, 'nodus', 'applications', 'jtag_rtl_flow', 'qa', 'nvtools_dqa')
references = os.path.join(nvtools_dqa, 'master_regress', 'references')

OTHER_PATTERN = re.compile(r'^(.+)_OTHER\d+_inst$')
EXT_FORMAT_PATTERN = re.compile(r'^ext\([^,]+,ec\d+\)$')
INT_FORMAT_PATTERN = re.compile(r'^int\(ic\d+\)$')


def get_ordered_insts_override(data):
    if isinstance(data, dict):
        if 'ordered_insts_override' in data:
            return data['ordered_insts_override']
        for value in data.values():
            result = get_ordered_insts_override(value)
            if result is not None:
                return result
    elif isinstance(data, list):
        for item in data:
            result = get_ordered_insts_override(item)
            if result is not None:
                return result
    return None


def get_ext_conn_part(data):
    if isinstance(data, dict):
        if 'ext_conn_part' in data:
            return data['ext_conn_part']
        for value in data.values():
            result = get_ext_conn_part(value)
            if result is not None:
                return result
    elif isinstance(data, list):
        for item in data:
            result = get_ext_conn_part(item)
            if result is not None:
                return result
    return None


def get_physical_hierarchy(data):
    if isinstance(data, dict):
        return data.get('physical_hierarchy', {})
    return {}


def load_yaml_file(filepath):
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"File not found: {filepath}")
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    if content.startswith('--- !!perl'):
        lines = content.split('\n', 1)
        content = '---\n' + (lines[1] if len(lines) > 1 else '')
    return yaml.safe_load(content)


def has_other_pattern(item):
    if isinstance(item, str):
        return bool(OTHER_PATTERN.match(item))
    return False


def has_ext_format(item):
    if isinstance(item, str):
        return bool(EXT_FORMAT_PATTERN.match(item))
    return False


def has_int_format(item):
    if isinstance(item, str):
        return bool(INT_FORMAT_PATTERN.match(item))
    return False


def collect_ext_conn_items(ext_conn_part):
    items = set()
    if not isinstance(ext_conn_part, dict):
        return items
    for chiplet, value in ext_conn_part.items():
        if isinstance(value, dict):
            for k, v in value.items():
                items.add(k)
                if isinstance(v, str):
                    items.add(v)
        elif isinstance(value, str):
            items.add(value)
    return items


def is_in_ext_conn_part(item, phys_ext, chip_ext):
    phys_items = collect_ext_conn_items(phys_ext)
    chip_items = collect_ext_conn_items(chip_ext)
    all_items = phys_items | chip_items
    if isinstance(item, str):
        base = item[:-5] if item.endswith('_inst') else item
        return item in all_items or base in all_items
    return False


def get_instance_names(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get('instances'), list):
        return None
    instance_names = []
    for inst in entry['instances']:
        if isinstance(inst, dict) and inst:
            instance_names.append(next(iter(inst.keys())))
        else:
            instance_names.append(inst)
    return instance_names


def expand_instances_recursive(chiplet_name, physical_hierarchy, visited=None, limitDepth=False, _depth=0):
    if visited is None:
        visited = set()
    if chiplet_name in visited:
        return [chiplet_name]
    visited.add(chiplet_name)
    
    entry = physical_hierarchy.get(chiplet_name)
    instance_names = get_instance_names(entry)
    if not instance_names:
        return []
    
    expanded = []
    for inst_name in instance_names:
        if has_other_pattern(inst_name):
            base = inst_name[:-5]
            if limitDepth and _depth >= 1:
                expanded.append([inst_name])
            else:
                nested = expand_instances_recursive(base, physical_hierarchy, visited.copy(), limitDepth, _depth + 1)
                expanded.append([inst_name] + nested)
        else:
            expanded.append(inst_name)
    return expanded


def generate_fix_for_chiplet(chiplet_name, expanded_instances, phys_ext, chip_ext):
    ic_count = 0
    ec_count = 0
    
    def fix_item(item):
        nonlocal ic_count, ec_count
        if isinstance(item, list) and len(item) > 0:
            first = item[0]
            if has_other_pattern(first):
                if is_in_ext_conn_part(first, phys_ext, chip_ext):
                    return [f'ext({chiplet_name},ec{ec_count})'] + item[1:]
                else:
                    fixed = [f'int(ic{ic_count})'] + item[1:]
                    ic_count += 1
                    return fixed
            return item
        elif isinstance(item, str):
            if has_other_pattern(item):
                if is_in_ext_conn_part(item, phys_ext, chip_ext):
                    result = f'ext({chiplet_name},ec{ec_count})'
                    ec_count += 1
                    return result
                else:
                    result = f'int(ic{ic_count})'
                    ic_count += 1
                    return result
        return item
    
    fixed = []
    for item in expanded_instances:
        fixed.append(fix_item(item))
    return fixed


def fix_ordered_insts_override(override_data, physical_hierarchy, phys_ext, chip_ext):
    if not isinstance(override_data, dict):
        return override_data, {}
    
    fixed = {}
    expansions = {}
    for chiplet, value in override_data.items():
        if chiplet not in physical_hierarchy:
            raise ValueError(f"Chiplet '{chiplet}' from ordered_insts_override not found in physical_hierarchy")
        
        expanded = expand_instances_recursive(chiplet, physical_hierarchy, limitDepth=False)
        expansions[chiplet] = expanded
        
        if not isinstance(value, list):
            fixed[chiplet] = value
            continue
        
        fixed[chiplet] = generate_fix_for_chiplet(chiplet, expanded, phys_ext, chip_ext)
    
    return fixed, expansions


def fix_ext_conn_part(ext_conn_data):
    if not isinstance(ext_conn_data, dict):
        return ext_conn_data
    
    fixed = {}
    for chiplet, value in ext_conn_data.items():
        if not isinstance(value, dict):
            fixed[chiplet] = value
            continue
        
        ec_count = 0
        fixed_inner = {}
        for k, v in value.items():
            if has_other_pattern(k) or has_other_pattern(k + '_inst'):
                fixed_inner[f'ec{ec_count}'] = v
                ec_count += 1
            else:
                fixed_inner[k] = v
        fixed[chiplet] = fixed_inner
    return fixed


def needs_oio_fix(current_oio, fixed_oio):
    if current_oio is None and fixed_oio is None:
        return False
    if current_oio is None or fixed_oio is None:
        return True
    return current_oio != fixed_oio


def needs_ext_fix(current_ext, fixed_ext):
    if current_ext is None and fixed_ext is None:
        return False
    if current_ext is None or fixed_ext is None:
        return True
    return current_ext != fixed_ext


def has_other_in_ext_conn(ext_conn_data):
    if not isinstance(ext_conn_data, dict):
        return False
    for chiplet, value in ext_conn_data.items():
        if isinstance(value, dict):
            for k in value.keys():
                if has_other_pattern(k) or has_other_pattern(k + '_inst'):
                    return True
    return False


def has_other_in_hierarchy_for_chiplets(chiplets, physical_hierarchy):
    for chiplet in chiplets:
        entry = physical_hierarchy.get(chiplet, {})
        instances = get_instance_names(entry)
        if instances:
            for inst in instances:
                if has_other_pattern(inst):
                    return True
    return False


def get_chiplets_with_other_in_ext_conn(ext_conn_data):
    if not isinstance(ext_conn_data, dict):
        return []
    chiplets = []
    for chiplet, value in ext_conn_data.items():
        if isinstance(value, dict):
            for k in value.keys():
                if has_other_pattern(k) or has_other_pattern(k + '_inst'):
                    chiplets.append(chiplet)
                    break
    return chiplets


def has_special_pattern_in_value(value):
    if isinstance(value, str):
        if has_other_pattern(value) or has_ext_format(value) or has_int_format(value):
            return True
        if '_OTHER' in value or 'int(' in value or 'ext(' in value:
            return True
    elif isinstance(value, list):
        for item in value:
            if has_special_pattern_in_value(item):
                return True
    return False


def get_chiplets_with_special_patterns_in_oio(oio_data):
    if not isinstance(oio_data, dict):
        return []
    chiplets = []
    for chiplet, value in oio_data.items():
        if has_special_pattern_in_value(value):
            chiplets.append(chiplet)
    return chiplets


def analyze_regress(regress_num):
    regress_dir = os.path.join(references, f'regress_{regress_num}.t')
    
    phys_path = os.path.join(regress_dir, 'gold', 'physical_hier.yaml')
    if not os.path.exists(phys_path):
        phys_path = os.path.join(regress_dir, 'gold', 'planner', 'physical_hier.yaml')
    if not os.path.exists(phys_path):
        raise FileNotFoundError(f"Physical hier file not found for regress_{regress_num}.t")
    
    chip_path = os.path.join(regress_dir, 'RUN.obj_x86_64_linux_rel7_gcc930', 'chip_config.yaml')
    if not os.path.exists(chip_path):
        raise FileNotFoundError(f"Chip config file not found for regress_{regress_num}.t")
    
    phys_data = load_yaml_file(phys_path)
    chip_data = load_yaml_file(chip_path)
    
    physical_hierarchy = get_physical_hierarchy(phys_data)
    
    chip_oio = get_ordered_insts_override(chip_data)
    chip_ext = get_ext_conn_part(chip_data)
    phys_ext = get_ext_conn_part(phys_data)
    
    oio_chiplets = list(chip_oio.keys()) if isinstance(chip_oio, dict) else []
    ext_chiplets = get_chiplets_with_other_in_ext_conn(chip_ext)
    
    phys_hier_from_oio = {}
    for chiplet in oio_chiplets:
        if chiplet in physical_hierarchy:
            phys_hier_from_oio[chiplet] = expand_instances_recursive(chiplet, physical_hierarchy, limitDepth=False)
    
    phys_hier_from_ext = {}
    for chiplet in ext_chiplets:
        if chiplet in physical_hierarchy:
            phys_hier_from_ext[chiplet] = expand_instances_recursive(chiplet, physical_hierarchy, limitDepth=False)
    
    fixed_oio_from_oio = {}
    for chiplet, expanded in phys_hier_from_oio.items():
        fixed_oio_from_oio[chiplet] = generate_fix_for_chiplet(chiplet, expanded, phys_ext, chip_ext)
    
    fixed_oio_from_ext = {}
    for chiplet, expanded in phys_hier_from_ext.items():
        fixed_oio_from_ext[chiplet] = generate_fix_for_chiplet(chiplet, expanded, phys_ext, chip_ext)
    
    def are_same_or_empty(dict1, dict2):
        if not dict1 or not dict2:
            return True
        common_keys = set(dict1.keys()) & set(dict2.keys())
        for k in common_keys:
            if dict1[k] != dict2[k]:
                return False
        return True
    
    oio_ext_same = are_same_or_empty(phys_hier_from_oio, phys_hier_from_ext)
    
    merged_fixed = {}
    merged_fixed.update(fixed_oio_from_ext)
    merged_fixed.update(fixed_oio_from_oio)
    
    oio_needs_fix = chip_oio != merged_fixed if (chip_oio or merged_fixed) else False
    
    fixed_ext = None
    ext_needs_fix = False
    if chip_ext and has_other_in_ext_conn(chip_ext):
        fixed_ext = fix_ext_conn_part(chip_ext)
        ext_needs_fix = chip_ext != fixed_ext
    
    return {
        'regress_num': regress_num,
        'chip_oio': chip_oio,
        'chip_ext': chip_ext,
        'phys_ext': phys_ext,
        'phys_hier_from_oio': phys_hier_from_oio,
        'phys_hier_from_ext': phys_hier_from_ext,
        'fixed_oio': merged_fixed if merged_fixed else None,
        'fixed_ext': fixed_ext,
        'oio_ext_same': oio_ext_same,
        'needs_oio_fix': oio_needs_fix,
        'needs_ext_fix': ext_needs_fix
    }


def format_yaml_value(value):
    if value is None:
        return 'NULL'
    if not value:
        return 'NULL'
    return yaml.dump(value, default_flow_style=False, sort_keys=False).rstrip('\n')


def generate_log(results, output_path):
    both_fixes = []
    oio_fixes = []
    ext_fixes = []
    no_fixes = []
    errors = []
    
    for r in results:
        if 'error' in r:
            errors.append(r)
        elif r['needs_oio_fix'] and r['needs_ext_fix']:
            both_fixes.append(r)
        elif r['needs_oio_fix']:
            oio_fixes.append(r)
        elif r['needs_ext_fix']:
            ext_fixes.append(r)
        else:
            no_fixes.append(r)
    
    lines = []
    lines.append("=" * 70)
    lines.append("RECHECKER ANALYSIS REPORT")
    lines.append("=" * 70)
    lines.append(f"\nSummary:")
    lines.append(f"  Both Fixes:           {len(both_fixes)}")
    lines.append(f"  ordered_insts Fixes:  {len(oio_fixes)}")
    lines.append(f"  ext_conn_part Fixes:  {len(ext_fixes)}")
    lines.append(f"  No Fixes:             {len(no_fixes)}")
    lines.append(f"  Errors:               {len(errors)}")
    lines.append("")
    
    def write_regress_section(r, fix_type):
        lines.append("")
        lines.append("#" * 70)
        lines.append(f"## regress_{r['regress_num']}, {fix_type}")
        lines.append("#" * 70)
        
        lines.append("\n[1] ordered_insts_override (chip-config):")
        lines.append(format_yaml_value(r['chip_oio']))
        
        lines.append("\n[2] ext_conn_part (chip-config):")
        lines.append(format_yaml_value(r['chip_ext']))
        
        lines.append("\n[3] ext_conn_part (physical_hier):")
        lines.append(format_yaml_value(r['phys_ext']))
        
        lines.append("\n[4] physical_hier expansion for chiplets in ordered_insts_override:")
        lines.append(format_yaml_value(r['phys_hier_from_oio']))
        
        lines.append("\n[5] physical_hier expansion for chiplets in ext_conn_part:")
        lines.append(format_yaml_value(r['phys_hier_from_ext']))
        
        lines.append("\n[6] fixed ordered_insts_override:")
        lines.append(format_yaml_value(r['fixed_oio']))
        
        lines.append("\n[7] fixed ext_conn_part:")
        lines.append(format_yaml_value(r['fixed_ext']))
        
        lines.append("\n" + "-" * 40)
        lines.append("STATUS:")
        if r['needs_oio_fix']:
            lines.append("  - ordered_insts_override NEEDS CHANGE")
        else:
            lines.append("  - ordered_insts_override: OK (no change needed)")
        
        if r['needs_ext_fix']:
            lines.append("  - ext_conn_part NEEDS CHANGE")
        else:
            lines.append("  - ext_conn_part: OK (no change needed)")
        
        if r['oio_ext_same']:
            lines.append("  - [4] and [5] are SAME (or one is empty)")
        else:
            lines.append("  - WARNING: [4] and [5] are DIFFERENT!")
        lines.append("-" * 40)
    
    if both_fixes:
        lines.append("\n" + "=" * 70)
        lines.append("BOTH FIXES REQUIRED")
        lines.append("=" * 70)
        for r in both_fixes:
            write_regress_section(r, "Both Fixes")
    
    if oio_fixes:
        lines.append("\n" + "=" * 70)
        lines.append("ORDERED_INSTS FIXES ONLY")
        lines.append("=" * 70)
        for r in oio_fixes:
            write_regress_section(r, "ordered inst Fixes")
    
    if ext_fixes:
        lines.append("\n" + "=" * 70)
        lines.append("EXT_CONN_PART FIXES ONLY")
        lines.append("=" * 70)
        for r in ext_fixes:
            write_regress_section(r, "ext conn part Fixes")
    
    if no_fixes:
        lines.append("\n" + "=" * 70)
        lines.append("NO FIXES REQUIRED")
        lines.append("=" * 70)
        for r in no_fixes:
            write_regress_section(r, "No Fixes")
    
    if errors:
        lines.append("\n" + "=" * 70)
        lines.append("ERRORS")
        lines.append("=" * 70)
        for r in errors:
            lines.append(f"\n## regress_{r['regress_num']}, Error")
            lines.append(f"  {r['error']}")
    
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    print(f"Log written to: {output_path}")


def generate_patch(results, output_path):
    patch = {}
    
    for r in results:
        if 'error' in r:
            continue
        if not r['needs_oio_fix'] and not r['needs_ext_fix']:
            continue
        
        regress_key = f"regress_{r['regress_num']}"
        patch[regress_key] = {}
        
        if r['needs_oio_fix']:
            patch[regress_key]['ordered_insts_override'] = {
                'current': r['chip_oio'],
                'fixed': r['fixed_oio']
            }
        
        if r['needs_ext_fix']:
            patch[regress_key]['ext_conn_part'] = {
                'current': r['chip_ext'],
                'fixed': r['fixed_ext']
            }
    
    with open(output_path, 'w', encoding='utf-8') as f:
        yaml.dump(patch, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
    print(f"Patch file written to: {output_path}")


def main():
    start = 1
    end = 112
    skip = [1, 10, 11, 17, 20, 21, 4, 5, 6, 7, 8, 16, 111, 2, 3, 9, 12, 15]
    
    suffix = f"_{sys.argv[1]}" if len(sys.argv) > 1 else ""
    log_path = os.path.join(master, f"logs/rechecker{suffix}.log")
    patch_path = os.path.join(master, f"logs/rechecker_patch{suffix}.yaml")
    
    results = []
    for i in range(start, end + 1):
        if i in skip:
            continue
        try:
            result = analyze_regress(i)
            results.append(result)
            status = []
            if result['needs_oio_fix']:
                status.append("OIO")
            if result['needs_ext_fix']:
                status.append("EXT")
            status_str = "+".join(status) if status else "OK"
            print(f"regress_{i}: {status_str}")
        except Exception as e:
            results.append({'regress_num': i, 'error': str(e)})
            print(f"regress_{i}: ERROR - {e}")
    
    generate_log(results, log_path)
    generate_patch(results, patch_path)


if __name__ == "__main__":
    main()
