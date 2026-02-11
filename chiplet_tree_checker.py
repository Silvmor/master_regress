#!/usr/bin/env python3
import os
import sys
import yaml

master = os.path.dirname(__file__)
nodus_client = "/home/scratch.oshitole_vlsi/hw/client_nodus_02"
nvtools_qa = os.path.join(nodus_client, 'nodus', 'applications', 'jtag_rtl_flow', 'qa', 'nvtools_dqa')

class ChipletNode:
    def __init__(self, name):
        self.name = name
        self.children = []

    def add_child(self, child):
        self.children.append(child)

def find_roots(chiplets):
    all_chiplets = set(chiplets.keys())
    contained = set()
    for name, data in chiplets.items():
        contains = data.get('contains_chiplets', '')
        if contains:
            child_names = [c.strip() for c in contains.split(',') if c.strip()]
            contained.update(child_names)
    roots = all_chiplets - contained
    return sorted(roots)

def find_roots_from_is_in_chiplet(chiplets):
    all_chiplets = set(chiplets.keys())
    has_parent = set()
    for name, data in chiplets.items():
        is_in = data.get('is_in_chiplet', {})
        if isinstance(is_in, dict) and is_in:
            has_parent.add(name)
    roots = all_chiplets - has_parent
    return sorted(roots)

def build_parent_map_from_is_in_chiplet(chiplets):
    parent_to_children = {}
    for name, data in chiplets.items():
        is_in = data.get('is_in_chiplet', {})
        if isinstance(is_in, dict):
            for parent_name in is_in.keys():
                if parent_name in chiplets:
                    if parent_name not in parent_to_children:
                        parent_to_children[parent_name] = []
                    if name not in parent_to_children[parent_name]:
                        parent_to_children[parent_name].append(name)
    return parent_to_children

def build_chiplet_tree(chiplets, root_name):
    if root_name not in chiplets:
        return None
    root = ChipletNode(root_name)
    root_data = chiplets[root_name]
    contains = root_data.get('contains_chiplets', '')
    if contains:
        child_names = [c.strip() for c in contains.split(',') if c.strip()]
        for child_name in child_names:
            child_node = build_chiplet_tree(chiplets, child_name)
            if child_node:
                root.add_child(child_node)
    return root

def build_tree_from_parent_map(parent_map, chiplets, root_name):
    if root_name not in chiplets:
        return None
    root = ChipletNode(root_name)
    children = parent_map.get(root_name, [])
    for child_name in sorted(children):
        child_node = build_tree_from_parent_map(parent_map, chiplets, child_name)
        if child_node:
            root.add_child(child_node)
    return root

def traverse_tree(node, visited=None):
    if visited is None:
        visited = []
    if node is None:
        return visited
    visited.append(node.name)
    for child in node.children:
        traverse_tree(child, visited)
    return visited

def print_tree(node, indent=0, lines=None):
    if lines is None:
        lines = []
    if node is None:
        return lines
    prefix = '  ' * indent
    lines.append(f"{prefix}{node.name}")
    for child in node.children:
        print_tree(child, indent + 1, lines)
    return lines

def load_chip_config(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    if content.startswith('--- !!perl'):
        lines = content.split('\n', 1)
        content = '---\n' + lines[1] if len(lines) > 1 else '---\n'
    return yaml.safe_load(content)

def check_chiplet_tree(regress_num):
    input_file = os.path.join(nvtools_qa, f'regress_{regress_num}.t', 'input', 'chip-config.yaml')
    if not os.path.exists(input_file):
        return None, f"File not found: {input_file}"
    
    data = load_chip_config(input_file)
    if data is None:
        return None, "Empty or invalid YAML file"
    partitioning = data.get('partitioning', {})
    chiplets = partitioning.get('chiplets', {})
    
    if not chiplets:
        return None, "No chiplets found in partitioning"
    
    all_chiplets = set(chiplets.keys())
    
    roots = find_roots(chiplets)
    trees = []
    reachable = set()
    for root_name in roots:
        tree = build_chiplet_tree(chiplets, root_name)
        if tree:
            trees.append(tree)
            reachable.update(traverse_tree(tree))
    missing = all_chiplets - reachable
    tree_lines = []
    for tree in trees:
        print_tree(tree, 0, tree_lines)
    
    parent_map = build_parent_map_from_is_in_chiplet(chiplets)
    fixed_roots = find_roots_from_is_in_chiplet(chiplets)
    fixed_trees = []
    fixed_reachable = set()
    for root_name in fixed_roots:
        tree = build_tree_from_parent_map(parent_map, chiplets, root_name)
        if tree:
            fixed_trees.append(tree)
            fixed_reachable.update(traverse_tree(tree))
    fixed_missing = all_chiplets - fixed_reachable
    fixed_tree_lines = []
    for tree in fixed_trees:
        print_tree(tree, 0, fixed_tree_lines)
    
    return {
        'all_chiplets': sorted(all_chiplets),
        'roots': roots,
        'reachable': sorted(reachable),
        'missing': sorted(missing),
        'tree': tree_lines,
        'is_single_root': len(roots) == 1,
        'fixed_roots': fixed_roots,
        'fixed_reachable': sorted(fixed_reachable),
        'fixed_missing': sorted(fixed_missing),
        'fixed_tree': fixed_tree_lines,
        'fixed_is_single_root': len(fixed_roots) == 1
    }, None

def format_result(result):
    lines = []
    root_status = "Single Root" if result['is_single_root'] else "Multiple Roots"
    lines.append(f"=== Tree from contains_chiplets ===")
    lines.append(f"Roots ({len(result['roots'])}) [{root_status}]:")
    lines.append(', '.join(result['roots']))
    lines.append('\nChiplet Tree:')
    for tree_line in result['tree']:
        lines.append(tree_line)
    lines.append(f"\nReachable ({len(result['reachable'])}):")
    lines.append(', '.join(result['reachable']))
    lines.append(f"\nMissing ({len(result['missing'])}):")
    lines.append(', '.join(result['missing']) if result['missing'] else 'None')
    
    fixed_status = "Single Root" if result['fixed_is_single_root'] else "Multiple Roots"
    lines.append(f"\n=== Tree from is_in_chiplet (Fixed) ===")
    lines.append(f"Roots ({len(result['fixed_roots'])}) [{fixed_status}]:")
    lines.append(', '.join(result['fixed_roots']))
    lines.append('\nChiplet Tree:')
    for tree_line in result['fixed_tree']:
        lines.append(tree_line)
    lines.append(f"\nReachable ({len(result['fixed_reachable'])}):")
    lines.append(', '.join(result['fixed_reachable']))
    lines.append(f"\nMissing ({len(result['fixed_missing'])}):")
    lines.append(', '.join(result['fixed_missing']) if result['fixed_missing'] else 'None')
    
    lines.append(f"\n=== Summary ===")
    lines.append(f"All Chiplets ({len(result['all_chiplets'])}): {', '.join(result['all_chiplets'])}")
    return lines

def generate_report(output_path, start=1, end=112, skip=[]):
    lines = []
    for i in range(start, end + 1):
        if i in skip:
            continue
        result, error = check_chiplet_tree(i)
        lines.append(f'regress_{i}.t:')
        lines.append('--------------------------------')
        if error:
            lines.append(f'ERROR: {error}')
        else:
            lines.extend(format_result(result))
        lines.append('\n################################\n')
    
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    print(f"Report written to: {output_path}")

def check_single(regress_num, skip=[]):
    if regress_num in skip:
        print(f'ERROR: regress_{regress_num}.t is in skip list (does not exist)')
        return
    result, error = check_chiplet_tree(regress_num)
    if error:
        print(f'ERROR: {error}')
        return
    for line in format_result(result):
        print(line)

def build_parent_map_from_contains_chiplets(chiplets):
    parent_to_children = {}
    for name, data in chiplets.items():
        contains = data.get('contains_chiplets', '')
        if contains:
            children = [c.strip() for c in contains.split(',') if c.strip()]
            parent_to_children[name] = set(children)
        else:
            parent_to_children[name] = set()
    return parent_to_children

def get_contains_chiplets_diff(regress_num):
    input_file = os.path.join(nvtools_qa, f'regress_{regress_num}.t', 'input', 'chip-config.yaml')
    if not os.path.exists(input_file):
        return None, None, f"File not found"
    
    data = load_chip_config(input_file)
    if data is None:
        return None, None, "Empty or invalid YAML"
    chiplets = data.get('partitioning', {}).get('chiplets', {})
    if not chiplets:
        return None, None, "No chiplets"
    
    expected_map = build_parent_map_from_is_in_chiplet(chiplets)
    current_map = build_parent_map_from_contains_chiplets(chiplets)
    
    for parent in expected_map:
        expected_map[parent] = set(expected_map[parent])
    
    roots_contains = set(find_roots(chiplets))
    roots_is_in = set(find_roots_from_is_in_chiplet(chiplets))
    roots_differ = roots_contains != roots_is_in
    
    diffs = []
    for parent, expected_children in expected_map.items():
        if parent not in chiplets:
            continue
        current_val = chiplets[parent].get('contains_chiplets', '')
        current_children = current_map.get(parent, set())
        
        missing_in_contains = expected_children - current_children
        if missing_in_contains:
            expected_val = ','.join(sorted(current_children | expected_children))
            diffs.append({
                'parent': parent,
                'current': current_val if current_val else '<empty>',
                'expected': expected_val,
                'missing': sorted(missing_in_contains)
            })
    
    has_hierarchy_diff = roots_differ or len(diffs) > 0
    return diffs, has_hierarchy_diff, None

def generate_diff_report(start=1, end=112, skip=[]):
    lines = []
    lines.append("Regressions with Tree Hierarchy Differences")
    lines.append("(contains_chiplets vs is_in_chiplet)")
    lines.append("=" * 70)
    
    for i in range(start, end + 1):
        if i in skip:
            continue
        result, error = check_chiplet_tree(i)
        if error:
            continue
        
        diffs, has_hierarchy_diff, diff_error = get_contains_chiplets_diff(i)
        if diff_error or not has_hierarchy_diff:
            continue
        
        lines.append(f"\nregress_{i}.t:")
        lines.append("-" * 50)
        
        lines.append("\n[Tree from contains_chiplets]")
        lines.append(f"Roots: {', '.join(result['roots'])}")
        for tree_line in result['tree']:
            lines.append(f"  {tree_line}")
        
        lines.append("\n[Tree from is_in_chiplet (Expected)]")
        lines.append(f"Roots: {', '.join(result['fixed_roots'])}")
        for tree_line in result['fixed_tree']:
            lines.append(f"  {tree_line}")
        
        if diffs:
            lines.append("\n[contains_chiplets Fixes Required]")
            for d in diffs:
                lines.append(f"  {d['parent']}:")
                lines.append(f"    current:  {d['current']}")
                lines.append(f"    expected: {d['expected']}")
                lines.append(f"    missing:  {', '.join(d['missing'])}")
        
        lines.append("")
    
    return '\n'.join(lines)

def generate_multi_root_summary(start=1, end=112, skip=[]):
    lines = []
    lines.append("Regressions with Multiple Roots (from contains_chiplets):")
    lines.append("=" * 60)
    for i in range(start, end + 1):
        if i in skip:
            continue
        result, error = check_chiplet_tree(i)
        if error:
            continue
        if not result['is_single_root']:
            lines.append(f"regress_{i}.t: {', '.join(result['roots'])}")
    
    lines.append("\n" + "=" * 60)
    lines.append("Regressions with Multiple Roots (from is_in_chiplet/Fixed):")
    lines.append("=" * 60)
    for i in range(start, end + 1):
        if i in skip:
            continue
        result, error = check_chiplet_tree(i)
        if error:
            continue
        if not result['fixed_is_single_root']:
            lines.append(f"regress_{i}.t: {', '.join(result['fixed_roots'])}")
    
    return '\n'.join(lines)

if __name__ == "__main__":
    start = 1
    end = 112
    skip = [1, 10, 11, 17, 20, 21, 4, 5, 6, 7, 8, 16, 111, 2, 3, 9, 12, 15]
    
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg.isdigit():
            check_single(int(arg), skip)
        elif arg == "multi":
            print(generate_multi_root_summary(start, end, skip))
        elif arg == "diff":
            output_path = os.path.join(master, "contains_chiplets_diff.log")
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(generate_diff_report(start, end, skip))
            print(f"Diff report written to: {output_path}")
        else:
            suffix = f"_{arg}"
            output_path = os.path.join(master, f"contains_chiplets{suffix}.log")
            generate_report(output_path, start, end, skip)
    else:
        output_path = os.path.join(master, "contains_chiplets.log")
        generate_report(output_path, start, end, skip)
