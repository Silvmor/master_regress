#!/usr/bin/env python3
import sys
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

nodus_client = "/home/scratch.oshitole_vlsi/hw/client_nodus_02"
nvtools_client = "/home/scratch.oshitole_vlsi_1/hw/client_03"
old_nvtools_qa = os.path.join(nvtools_client, 'qa', 'i1500')
new_nvtools_qa = os.path.join(nodus_client, 'nodus', 'applications', 'jtag_rtl_flow', 'qa', 'nvtools_dqa')


def copy_master_to_regressions(start, end, skip):
    for i in range(start, end + 1):
        if i in skip:
            continue
        regress_dir = os.path.join(new_nvtools_qa, f'regress_{i}.t')
        master_dir = os.path.join(new_nvtools_qa,"master_regress")
        os.makedirs(regress_dir, exist_ok=True)

        inp_src = os.path.join(master_dir, 'input')
        src_src = os.path.join(master_dir, 'src')
        
        inp_dst = os.path.join(regress_dir, 'input')
        src_dst = os.path.join(regress_dir, 'src')

        if os.path.exists(inp_dst):
            shutil.rmtree(inp_dst)
        if os.path.exists(src_dst):
            shutil.rmtree(src_dst)
        
        shutil.copytree(inp_src, inp_dst)
        shutil.copytree(src_src, src_dst)

        if os.path.exists(os.path.join(regress_dir, 'SConstruct')):
            os.remove(os.path.join(regress_dir, 'SConstruct'))
        shutil.copy2(os.path.join(master_dir, 'SConstruct'), regress_dir)

    print("Step 1: Copied from master to regressions")

def copy_nvtools_to_reference(start, end, skip):
    def copy_single_regression(i):
        src_dir = os.path.join(old_nvtools_qa, f'regress_{i:02d}.t')
        dst_dir = os.path.join(new_nvtools_qa, "master_regress", "references", f'regress_{i}.t')
        subprocess.run(f'rm -rf {dst_dir}', shell=True)
        subprocess.run(f'cp -rf {src_dir} {dst_dir}', shell=True)
        print(f"<= Copied: regress_{i}.t [Nvtools] -> references")

    indices = [i for i in range(start, end + 1) if i not in skip]
    with ThreadPoolExecutor() as executor:
        executor.map(copy_single_regression, indices)
    print("Step 2: Copied from nvtools to references")

def copy_reference_to_regressions(start, end, skip):
    def copy_single_regression(i):
        regress_ref = os.path.join(new_nvtools_qa, "master_regress", "references", f'regress_{i}.t')
        regress_dest = os.path.join(new_nvtools_qa, f'regress_{i}.t')

        gold_src = os.path.join(regress_ref, 'gold')
        inp_src = os.path.join(regress_ref, 'RUN.obj_x86_64_linux_rel7_gcc930')

        gold_dst = os.path.join(regress_dest, 'gold')
        inp_dst = os.path.join(regress_dest, 'input')

        os.makedirs(inp_dst, exist_ok=True)

        #Copy 3 files to input (src_rel_path, dst_filename)
        for src_rel_path, dst_filename in (
            ('chip_config.yaml', 'chip_config.yaml'),
            ('jrtmap.yml', 'jrtmap.yml'),
            (os.path.join('dft_jtagreg', 'jtagreg', 'full.partitioning_info.yml'), 'full.partitioning_info.yml'),
        ):
            src_file = os.path.join(inp_src, src_rel_path)
            dst_file = os.path.join(inp_dst, dst_filename)
            if os.path.exists(src_file) and not os.path.exists(dst_file):
                shutil.copy2(src_file, dst_file)

        #Copy dft_jtagreg directory to input
        shutil.copytree(os.path.join(inp_src, 'dft_jtagreg'), os.path.join(inp_dst, 'dft_jtagreg'), dirs_exist_ok=True, symlinks=True, ignore_dangling_symlinks=True)

        #Copy gold directory
        if os.path.exists(gold_dst):
            shutil.rmtree(gold_dst)
        if not os.path.exists(gold_dst):
            subprocess.run(f'cp -rf {gold_src} {gold_dst}', shell=True)

        print(f"<= Copied: references -> regress_{i}.t [Nodus]")

    indices = [i for i in range(start, end + 1) if i not in skip]
    with ThreadPoolExecutor() as executor:
        executor.map(copy_single_regression, indices)
    print(f"Step 3: copied from reference to regression input and gold")

def process_chip_config_yaml(start, end, skip):
    import yaml
    for i in range(start, end + 1):
        if i in skip:
            continue
        inp_dir = os.path.join(new_nvtools_qa, f'regress_{i}.t', 'input')
        src_yaml = os.path.join(inp_dir, 'chip_config.yaml')
        dest_yaml = os.path.join(inp_dir, 'chip-config.yaml')
        if os.path.exists(dest_yaml):
            os.remove(dest_yaml)
        if not os.path.exists(src_yaml):
            print(f"Source chip_config.yaml file not found: regress_{i}.t")
            continue  
        if os.path.exists(src_yaml):
            shutil.copy2(src_yaml, dest_yaml)
        if not os.path.exists(dest_yaml):
            print(f"Destination chip-config.yaml file not found: regress_{i}.t")
            continue

        with open(dest_yaml, 'r', encoding='utf-8') as f:
            content = f.read()
        content_version_01 = content
        header = ''
        if content.startswith('--- !!perl'):
            lines = content.split('\n', 1)
            header = lines[0] + '\n'
            content_version_01 = '---\n' + (lines[1] if len(lines) > 1 else '')

        content_version_02 = content_version_01.replace('test_master', 'dcm').replace('testmaster', 'dcm')

        data = yaml.safe_load(content_version_02)
        data = fix_contains_chiplet(data, i)

        final_content = header + yaml.dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)

        if final_content != content:
            with open(dest_yaml, 'w', encoding='utf-8') as f:
                f.write(final_content)
            print(f"<= Fixed: regress_{i}.t")
        else:
            print(f"<= No changes: regress_{i}.t")
    # first  fix test master to dcm
    # second fix_contains_chiplet
    # third fix_ordered_insts_override and ext_conn_part [pending]

def fix_contains_chiplet(data, regress_num):
    if data is None:
        return data
    
    chiplets = data.get('partitioning', {}).get('chiplets', {})
    if not chiplets:
        return data
    
    expected_map = {}
    for name, cdata in chiplets.items():
        is_in = cdata.get('is_in_chiplet', {})
        if isinstance(is_in, dict):
            for parent_name in is_in.keys():
                if parent_name in chiplets:
                    if parent_name not in expected_map:
                        expected_map[parent_name] = set()
                    expected_map[parent_name].add(name)
    
    for parent, expected_children in expected_map.items():
        if parent not in chiplets:
            continue
        current_val = chiplets[parent].get('contains_chiplets', '')
        current_children = set(c.strip() for c in current_val.split(',') if c.strip()) if current_val else set()
        
        missing = expected_children - current_children
        if missing:
            existing_list = [c.strip() for c in current_val.split(',') if c.strip()] if current_val else []
            existing_list.extend(sorted(missing))
            chiplets[parent]['contains_chiplets'] = ','.join(existing_list)
    
    return data

def make_chip_config_json(start, end, skip):
    for i in range(start, end + 1):
        if i in skip:
            continue
        chip_yaml = os.path.join(new_nvtools_qa, f'regress_{i}.t', 'input', 'chip-config.yaml')

        cmd = f"python3 {nodus_client}/nodus/utilities/jtag_rtl/designs/yaml_to_json.py {chip_yaml}"
        subprocess.run(cmd, shell=True)

def process_chip_config_json(start, end, skip):
    import json
    
    keys_to_fix = ['has_ieee1500_int_connector', 'has_ieee1500_ext_connector', 'has_ieee1500_ext_pipeline']
    
    def fix_string_numbers(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in keys_to_fix and v == "1":
                    obj[k] = 1
                else:
                    fix_string_numbers(v)
        elif isinstance(obj, list):
            for item in obj:
                fix_string_numbers(item)
    
    def fix_ordered_insts_override(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == 'ordered_insts_override':
                    for key, arr in v.items():
                        if isinstance(arr, list):
                            v[key] = [[item] if isinstance(item, str) else item for item in arr]
                else:
                    fix_ordered_insts_override(v)
        elif isinstance(obj, list):
            for item in obj:
                fix_ordered_insts_override(item)
    
    for i in range(start, end + 1):
        if i in skip:
            continue
        config_file = os.path.join(new_nvtools_qa, f'regress_{i}.t', 'input', 'chip-config.json')
        if not os.path.exists(config_file):
            print(f"Config file not found: regress_{i}.t")
            continue
        
        with open(config_file, 'r') as f:
            original = f.read()
            data = json.loads(original)
        
        fix_string_numbers(data)
        fix_ordered_insts_override(data)
        
        modified = json.dumps(data, indent=4)
        if modified != original.rstrip():
            with open(config_file, 'w') as f:
                f.write(modified)
            print(f"<= Fixed: regress_{i}.t")
        else:
            print(f"<= No changes: regress_{i}.t")
    print("Step 4|5: Processed chip configs JSONS")

def run_all_regressions(start, end, skip, max_workers=16):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    def run_scons(regress_dir):
        print(f"Running: {regress_dir}")
        result = subprocess.run('scons', shell=True, cwd=regress_dir, capture_output=True, text=True)
        name = os.path.basename(regress_dir)
        if result.returncode == 0:
            return f"PASS: {name}"
        return f"FAIL: {name}\n{result.stderr}"

    regress_dirs = []
    for i in range(start, end + 1):
        if i in skip:
            continue
        regress_dir = os.path.join(new_nvtools_qa, f'regress_{i}.t')
        if os.path.exists(regress_dir):
            regress_dirs.append(regress_dir)
    
    print(f"Running {len(regress_dirs)} regressions in parallel (max_workers={max_workers})")
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(run_scons, d): d for d in regress_dirs}
        for future in as_completed(futures):
            print(future.result())
    
    print("All regressions complete")
       
def main():
    start = 1
    end =112
    skip = [1,10,11,17,20,21] #old format
    missing = [4,5,6,7,8,16,111]
    missing_chip_config = [2, 3, 9, 12, 15] #and all old form
    skip += missing
    skip += missing_chip_config
    skip +=[81]

    # copy_master_to_regressions(start, end, skip)
    # copy_nvtools_to_reference(start, end, skip)
    # copy_reference_to_regressions(start, end, skip)
    # process_chip_config_yaml(start, end, skip)
    # make_chip_config_json(start, end, skip)
    # process_chip_config_json(start, end, skip)
    run_all_regressions(start, end, skip)

if __name__ == "__main__":
    main()
    # run_all_regressions(96, 106, [])
    pass

