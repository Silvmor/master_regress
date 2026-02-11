#!/usr/bin/env python3
"""

PHASE 1: Architecture Planning (jtag_arch_planner)
1. MergeInstructionMaps (chip level)
2. JtagArchPlanner (chip level - creates nv_top_jtag_rtl_flow.json)
3. UnitAnalysis (partition level - creates partition/*_cli_graph.json)
4. PartitionStitching (chip level - stitches partition graphs into chip graph)

PHASE 2: Network Generation (jtag_build_network)
1. BuildNetwork (chiplet level - generates IEEE1500 network)
2. Logic_Builder (partition + chiplet levels - generates wrapper logic)
3. Connections (chiplet level - generates connection RTL)

PHASE 3: Collaterals Generation (jtag_build_collaterals)
1. Copy_Files (chip + chiplet levels - copies planner outputs)
2. Merge_Chiplet_JRDs (chiplet + chip levels)
3. DFT_Programming (chiplet + chip levels)
4. Gen_Default_Chip_Fuse (chip level)
5. Gen_Fuse_Buffers (chiplet + chip levels)
6. BuildCollaterals (chiplet + chip levels - generates noscanRelease, etc.)

Author: JTAG RTL Flow Team
"""

import os
import sys
import asyncio
import json
import re
from pathlib import Path
import subprocess  # For subprocess orchestrator pattern

def extract_chip_name(config_path):
    try:
        with open(config_path, 'r') as f:
            for line in f:
                match = re.match(r'^\s*CHIP_NAME:\s*(.+)\s*$', line)
                if match:
                    return match.group(1).strip()
    except Exception as e:
        print(f"Error reading chip config: {e}")
        return None
    return None

def find_darvin_infra_path():
    """Find the darvin_infra package path from the shared release location."""
    shared_base = '/home/ip/shared/nodus/utilities/darvin_infra'
    if not os.path.isdir(shared_base):
        return None
    
    try:
        version_dirs = [d for d in os.listdir(shared_base) 
                       if os.path.isdir(os.path.join(shared_base, d)) and d[0].isdigit()]
        if not version_dirs:
            return None
        
        def version_key(v):
            try:
                return [int(p) for p in v.split('.')]
            except:
                return [0]
        version_dirs.sort(key=version_key, reverse=True)
        
        for ver in version_dirs:
            ver_path = os.path.join(shared_base, ver)
            pkg_path = os.path.join(ver_path, 'darvin_infra')
            if os.path.isdir(pkg_path):
                return ver_path
            subdirs = [d for d in os.listdir(ver_path) 
                      if os.path.isdir(os.path.join(ver_path, d))]
            for subdir in subdirs:
                sub_path = os.path.join(ver_path, subdir)
                pkg_path = os.path.join(sub_path, 'darvin_infra')
                if os.path.isdir(pkg_path):
                    return sub_path
    except Exception as e:
        print(f"Warning: Error finding darvin_infra: {e}")
    
    return None

# Add darvin_infra to Python path
darvin_infra_path = find_darvin_infra_path()
if darvin_infra_path:
    sys.path.insert(0, darvin_infra_path)

# Add application path to import jtag_rtl_flow
test_dir = Path(__file__).parent.parent.absolute()  
app_root = test_dir.parent.parent.parent.absolute()  
sys.path.insert(0, str(app_root))

from jtag_rtl_flow.jtag_rtl_flow import run as run_jtag

# Set environment variables
os.environ["DFT_REGRESSION_NO_PERFORCE"] = "1"
nvdev = Path("/home/nvtools/latest")
os.environ["NVDEV"] = str(nvdev)
os.environ["NVTOOLS_ROOT"] = str(nvdev)
os.environ['DFT_TOP_FLOW_NO_DATABASE'] = "1"

# Get test paths
input_dir = test_dir / "input"
run_dir = test_dir / "run"
chip_config_path = input_dir / "chip-config.yaml"

# Set environment variables required by FlowManager execution scripts
planner_dir = run_dir / "output-dir" / "jtag_arch_planner"
os.environ["PLANNER_DIR"] = str(planner_dir)
os.environ["INPUT_JSON"] = str(input_dir / "force_input_jtag_rtl_flow.json")
os.environ["DARVIN_DB_PATH"] = ""  # Will be set by create_darvin_graph() before flow starts

# Set PERL5LIB for nvtools Perl modules (required by Viva .vx scripts)
os.environ["PERL5LIB"] = "/home/nvtools/latest/nvtools/perlib"
os.environ["TOPGUN_QUERY_RELEASE"] = "/home/ip/shared/inf/topgun/4.0/20240610_77031009/perlib" #[HARDCODED]

# Define Phase 2 output directory (used by run_jtag_flow_network)
network_dir = run_dir / "output-dir" / "jtag_network"

# logging of test
log_file = run_dir / "test_setup_log.txt"
log = open(log_file, "w")

def logMsg(message):
    log.write(message)
    print(message)
    log.flush()

def create_darvin_graph():
    """Create darvin graph from chip config before running the flow."""
    darvin_graph_dir = run_dir / "darvin_graph"
    darvin_graph_dir.mkdir(parents=True, exist_ok=True)
    
    logMsg("=" * 80)
    logMsg("PRE-FLOW: Creating Darvin Graph from Chip Config")
    logMsg("=" * 80)
    
    try:
        import darvin_infra
        from darvin_infra.darvin_api import createGraphFromChipConfig
        logMsg("Successfully imported createGraphFromChipConfig from darvin_infra.darvin_api")
    except ImportError as e:
        logMsg(f"WARNING: Could not import darvin_infra: {e}")
        logMsg("Skipping graph creation, flow will use fallback mode")
        return None
    
    chip_name = extract_chip_name(chip_config_path) or 'nv_top'
    
    log_file_path = darvin_graph_dir / "darvin_api.log"
    
    logMsg(f"Creating graph for chip: {chip_name}")
    logMsg(f"Using chip_config: {chip_config_path}")
    logMsg(f"Output directory: {darvin_graph_dir}")
    logMsg(f"Log file: {log_file_path}")
    
    spec_path = None
    try:
        darvin_infra_pkg_dir = os.path.dirname(darvin_infra.__file__)
        darvin_infra_root = os.path.dirname(darvin_infra_pkg_dir)
        data_dir = os.path.join(darvin_infra_root, "data")
        if os.path.exists(data_dir):
            spec_path = data_dir
            logMsg(f"Using spec files from: {spec_path}")
    except Exception as e:
        logMsg(f"Warning: Could not determine spec path: {e}")
    
    try:
        graph_dir = createGraphFromChipConfig(
            chip=chip_name,
            chipConfig=str(chip_config_path),
            outputDir=str(darvin_graph_dir),
            logFile=str(log_file_path),
            outputFormat="json",
            specPath=spec_path
        )
        
        if graph_dir:
            logMsg(f"SUCCESS: Graph created at: {graph_dir}")
            graph_path = os.path.join(graph_dir, "graph")
            os.environ["DARVIN_DB_PATH"] = graph_path
            logMsg(f"Set DARVIN_DB_PATH={graph_path}")
            logMsg("=" * 80)
            return graph_path
        else:
            logMsg("WARNING: Graph creation returned empty path")
            logMsg("=" * 80)
            return None
            
    except Exception as e:
        logMsg(f"ERROR: Failed to create graph: {e}")
        logMsg("=" * 80)
        return None

if not chip_config_path.exists():
    logMsg(f"ERROR: Chip config not found at {chip_config_path}")
    sys.exit(1)

# Create run directory
run_dir.mkdir(parents=True, exist_ok=True)

logMsg(f"✓ Chip config: {chip_config_path}")
logMsg(f"✓ Input dir: {input_dir}")

# CustomOptions path (will be auto-generated by flow if it doesn't exist)
custom_options_path = run_dir / "custom_flow_options.yml"

logMsg(f"✓ CustomOptions: {custom_options_path}")
logMsg(f"  - Will be auto-generated by flow from INPUT_JSON if not found")
logMsg(f"✓ Chiplet configs will be auto-generated by FlowManager during execution:")
logMsg(f"  - Each chiplet step generates its own config via generate_jtag_config.py")
logMsg(f"  - Output: {run_dir}/output-dir/network_input_json/{{chiplet}}_jtag_rtl_flow.json")

async def run_jtag_flow():
    """
    Run complete JTAG arch planner flow at chip level.
    
    Flow steps (automatic via dependencies):
    1. MergeInstructionMaps/chip - Merge instruction maps
    2. JtagArchPlanner/chip - Create chip-level graph (nv_top_jtag_rtl_flow.json)
    3. UnitAnalysis/partition - Process each partition (create *_cli_graph.json)
    4. PartitionStitching/chip - Stitch partition graphs into chip graph
    """
    print("=" * 80)
    print("JTAG RTL Flow - Complete Chip-Level Architecture Planning")
    print("=" * 80)
    
    # Set environment variables for MergeInstructionMaps step
    local_instr_map = input_dir / "local_instruction_map.yaml"
    design_instr_map = Path(nvdev) / "nvtools" / "rtl" / "vlib" / "ieee1500" / "instruction_map.yaml" 
    #design_instr_map = app_root / "designs" / "rtl" / "vlib" / "ieee1500" / "instruction_map.yaml" 
    output_instr_map = run_dir / "output-dir" / "jtag_arch_planner" / "instruction_map_merged.yaml"
    output_instr_map.parent.mkdir(parents=True, exist_ok=True)
    
    os.environ["LOCAL_INSTRUCTION_MAP"] = str(local_instr_map)
    os.environ["DESIGN_INSTRUCTION_MAP"] = str(design_instr_map)
    os.environ["OUTPUT_INSTRUCTION_MAP"] = str(output_instr_map)
    os.environ["IJTAG_FLAG"] = "ijtag"  
    
    # Set partition list for stitching
    partitions = ["GMGT1PE", "GMGT0PE", "GMGP1PES", "GMGG0SC", "GMGSM0SDLQA", 
                  "GMGPAD0PEX0", "GMGPAD0HBMD0", "GMGS0HB"]
    os.environ["DESIGN_PARTITIONS"] = ",".join(partitions)
    
    # Set TOP environment variable for chip-level steps
    os.environ["TOP"] = "nv_top"
    
    # Note: Stitching config auto-selected by jtag_setup.py from -input_dir
    # It looks for: {input_dir}/nv_top_partition_stitching.json
    
    print(f"✓ Local instruction map: {local_instr_map}")
    print(f"✓ Design instruction map: {design_instr_map}")
    print(f"✓ Output (merged) map: {output_instr_map}")
    print(f"✓ Design partitions: {', '.join(partitions)}")
    print("=" * 80)
    
    # Run complete flow - all steps run automatically via dependencies
    kwargs = {
        "-flow": "jtag_arch_planner",
        #"-partition": ",".join(partitions),  # Required for UnitAnalysis/partition step
        "-chipConfig": str(chip_config_path),
        "-input_dir": str(planner_dir / "input_json"),  # Tools read configs from $PLANNER_DIR/input_json/
        "-top": "nv_top",
        "-chip": "nv_top",
        "-dftSubCategory": "insertion"
    }
    
    print("\nLaunching complete flow...")
    print("  Step 1: MergeInstructionMaps/chip")
    print("  Step 2: JtagArchPlanner/chip (creates nv_top_jtag_rtl_flow.json)")
    print("  Step 3: UnitAnalysis/partition (creates partition graphs)")
    print("  Step 4: PartitionStitching/chip (stitches everything together)")
    print("=" * 80)
    await run_jtag(**kwargs)
        
    print("\n" + "=" * 80)
    print("✓ FLOW COMPLETED SUCCESSFULLY")
    print("✓ Outputs:")
    print(f"  - Merged instruction map: {output_instr_map}")
    print(f"  - Chip-level graph: output-dir/jtag_arch_planner/nv_top_jtag_rtl_flow.json")
    print(f"  - Partition graphs: output-dir/jtag_arch_planner/*/​*_cli_graph.json")
    print("=" * 80)

async def run_jtag_flow_network():
    """
    Run JTAG Build Network + Logic_Builder + Connections flow through the server.
    
    This test runs the complete flow:
    - BuildNetwork: Generates IEEE1500 network for each chiplet
    - Logic_Builder: Generates IEEE1500 wrapper logic (partition + chiplet modes)
    - Connections: Generates IEEE1500 connection RTL
    """
    # Set Phase 2 environment variables
    os.environ["PLANNER_DIR"] = str(planner_dir)  # Phase 1 output directory
    os.environ["jrd_path"] = str(planner_dir)  # ← FIXED: Point to Phase 1 outputs (ALL.jrd files)
    os.environ["instruction_map"] = str(planner_dir / "instruction_map_merged.yaml")  
    os.environ["CONNECTIONS_DIR"] = str(network_dir)
    os.environ["INPUT_JSON"] = str(input_dir / "force_input_jtag_network.json")
    os.environ["FUSEGEN_CONFIG"] = str(input_dir / "chip-config.yaml")
    os.environ["ABS_FUSEGEN_CONFIG"] = str(input_dir / "chip-config.yaml")

    #os.environ["my_cell"] = (
    #        "/home/cad/depot/qa/pkgTool/genpads.t/maxwell/gm204hier/vlib/librarycells/gmlit2/cells -libcells "
    #        "/home/scratch.prabhavk_vlsi/prabhavk_nvtools_client/qa/i1500/vlib -libcells "
    #        "/home/scratch.prabhavk_vlsi/prabhavk_nvtools_client/nvtools/rtl/vlib/ieee1500 -libcells "
    #        "/home/scratch.prabhavk_vlsi/prabhavk_nvtools_client/nvtools/rtl/vlib/SHA -libcells "
    #        "/home/libs/common/std_cell/generic/25773214_11072024/vlib"
    #        )
    #os.environ['physical_hier_yml'] = "/home/scratch.mdavidstalin_vlsi_2/mic_nodus_client_2/nodus/applications/jtag_rtl_flow/qa/flow_run/jtag_flow_run_network.t/run/output-dir/jtag_arch_planner/physical_hier.yaml"
    #os.environ['Config_path'] = "/home/scratch.mdavidstalin_vlsi_2/mic_nodus_client_2/nodus/applications/jtag_rtl_flow/qa/flow_run/jtag_flow_run_network.t/input/chip-config.yaml"
    #os.environ['project'] = "gp100"
    #os.environ['viva_defines'] = "JTAGREG_CONFIG=/home/scratch.mdavidstalin_vlsi_2/mic_nodus_client_2/nodus/applications/jtag_rtl_flow/qa/flow_run/jtag_flow_run_network.t/input/chip-config.yaml"
    #os.environ['viva_inc_dir'] = (
    #        "/home/scratch.prabhavk_vlsi/prabhavk_nvtools_client/qa/i1500/vlib -viva_inc_dir "
    #        "/home/nvtools/latest/nvtools/rtl/vlib/ieee1500"
    #        )
    #os.environ['connections_mode'] = "topgun"
    #os.environ['verilog_output_ext'] = "v"

    ## TEMP FIX: Copy physical_hier.yaml from input to planner directory
    #os.system(f"cp -f {input_dir}/physical_hier.yaml {planner_dir}/physical_hier.yaml")
    #print("✓ Copied physical_hier.yaml to planner directory (TEMP FIX)")
    # TEMP FIX: Copy physical_hier.yaml from input to planner directory
    #os.system(f"cp -rf {test_dir}/../jtag_flow_network.t/input/dcm_GMG_S0/jtagreg* {planner_dir}/dcm_GMG_S0/.")
    #os.system(f"cp -rf {test_dir}/../jtag_flow_network.t/input/dcm_GMG_S0/dynamic_jrds {planner_dir}/dcm_GMG_S0/.")
    #print("✓ Copied jtagreg,jtagreg_temp and dynamic_jrds to planner directory/dcm_GMG_S0 (TEMP FIX)")

    #PRG_SIB.jrd is manually copied
    #os.system(f"cp -f {input_dir}/instruction_map_merged.yaml {planner_dir}/instruction_map_merged.yaml")
  

    print("=" * 80)
    print("JTAG RTL Flow - Build Network + Logic_Builder + Connections")
    print("=" * 80)
    print(f"App Root: {app_root}")
    print(f"Test Dir: {test_dir}")
    print(f"Processing sibling chiplets in parallel: GMG_S0, GMG_G0, GMG_T0")
    print(f"Config Files: chip-config.json (BuildNetwork), chip-config.yaml (Logic_Builder)")
    print("=" * 80)
    
    # Build kwargs for JtagRtlFlowServer
    # Configs will be auto-generated by FlowManager to output-dir/network_input_json/
    kwargs = {
        "-flow": "jtag_build_network",
        "-input_dir": str(run_dir / "output-dir" / "network_input_json"),  # FlowManager generates configs here
        "-top": "nv_top",                               # Top module name
        "-chip": "nv_top",                              # Chip name
        "-dftSubCategory": "insertion",                 # Must be a valid dftsub.pl category
        "-customOptions": str(custom_options_path),     # Path to customOptions (auto-generated above if needed)
        "-INPUT_JSON": str(input_dir / "force_input_jtag_network.json"),  # Input JSON for config generation
        "-PROJECT": "gp100"                             # Project name for nvtools scripts (registered variable)
    }
    

    print("\n" + "=" * 80)
    print("Launching Complete JTAG Flow for all chiplets (parallel LSF jobs)")
    print("Flow Steps:")
    print("  1. BuildNetwork/chiplet - Generate IEEE1500 network (parallel)")
    print("  2. Logic_Builder/partition - Generate partition wrapper logic (uses pre-generated gp100_*.v)")
    print("  3. Logic_Builder/chiplet - Generate chiplet wrapper logic (depends on partition)")
    print("  4. Connections/chiplet - Generate connection RTL (depends on chiplet)")
    print("=" * 80)
    
    await run_jtag(**kwargs)
    
    print("\n" + "=" * 80)
    print("✓ COMPLETE JTAG FLOW LAUNCHED SUCCESSFULLY")
    print("✓ Check LSF jobs and output directories:")
    print("  - run.A/BuildNetwork_chiplet.0/")
    print("  - run.A/Logic_Builder_partition.0/")
    print("  - run.A/Logic_Builder_chiplet.0/")
    print("  - run.A/Connections_chiplet.0/")
    print("=" * 80)

async def run_jtag_flow_collaterals():
    """
    Run JTAG Build Collaterals flow through the server.
    
    This phase generates collaterals for all chiplets:
    - Copy_Files: Copies planner outputs and generates configs
    - Merge_Chiplet_JRDs: Merges JRD files
    - DFT_Programming: Generates DFT programming files
    - Gen_Default_Chip_Fuse: Generates chip fuse files
    - Gen_Fuse_Buffers: Generates fuse buffer files
    - BuildCollaterals: Generates IEEE1500 collaterals (noscanRelease, etc.)
    """
    print("=" * 80)
    print("JTAG RTL Flow - Build Collaterals")
    print("=" * 80)
    
    # Set Phase 3 environment variables
    # Phase 3 uses outputs from Phase 1 (planner_dir)
    collaterals_dir = run_dir / "output-dir" / "jtag_collaterals"
    os.environ["PLANNER_DIR"] = str(planner_dir)  # Phase 1 outputs
    os.environ["COLLATERALS_DIR"] = str(collaterals_dir)
    os.environ["INPUT_JSON"] = str(input_dir / "force_input_jtag_rtl_flow_collaterals.json")
    os.environ["instruction_map"] = str(planner_dir / "instruction_map_merged.yaml")
    os.environ["jrd_path"] = str(planner_dir)  # jtagreg directory
    
    # CustomOptions for collaterals (will be auto-generated)
    collaterals_custom_options = collaterals_dir / "collateral_input_files" / "custom_flow_options.yml"
    
    print(f"App Root: {app_root}")
    print(f"Test Dir: {test_dir}")
    print(f"✓ PLANNER_DIR (Phase 1 outputs): {planner_dir}")
    print(f"✓ COLLATERALS_DIR: {collaterals_dir}")
    print(f"✓ INPUT_JSON: {input_dir / 'force_input_jtag_rtl_flow_collaterals.json'}")
    print(f"✓ CustomOptions (auto-generated): {collaterals_custom_options}")
    print(f"Processing chiplets: GMG_S0, GMG_G0, GMG_T0")
    print("=" * 80)
    os.system(f"cp -rf {input_dir}/pd_chiplet_mapping.yml {planner_dir}/jtagreg/.")
    print(f"TEMP FIX: Copied pd_chiplet_mapping.yml")
    # Build kwargs for JtagRtlFlowServer
    kwargs = {
        "-flow": "jtag_build_collaterals",
        "-input_dir": str(collaterals_dir / "collateral_input_files"),
        "-chipConfig": str(input_dir / "chip-config.yaml"),  # Note: .yaml for collaterals
        "-top": "nv_top",
        "-chip": "nv_top",
        "-customOptions": str(collaterals_custom_options),
        "-INPUT_JSON": str(input_dir / "force_input_jtag_rtl_flow_collaterals.json"),
        "-dftSubCategory": "insertion"
    }
    
    print("\n" + "=" * 80)
    print("Launching Collaterals Generation for all chiplets (parallel LSF jobs)")
    print("Flow Steps:")
    print("  1. Copy_Files/chiplet - Copy planner outputs and generate configs")
    print("  2. Copy_Files/chip - Copy planner outputs and generate custom_flow_options.yml")
    print("  3. Merge_Chiplet_JRDs - Merge JRD files")
    print("  4. DFT_Programming - Generate DFT programming files")
    print("  5. Gen_Default_Chip_Fuse - Generate chip fuse files")
    print("  6. Gen_Fuse_Buffers - Generate fuse buffer files")
    print("  7. BuildCollaterals/chiplet - Generate chiplet collaterals")
    print("  8. BuildCollaterals/chip - Generate chip collaterals")
    print("=" * 80)
    
    await run_jtag(**kwargs)
    
    print("\n" + "=" * 80)
    print("✓ COLLATERALS GENERATION LAUNCHED SUCCESSFULLY")
    print("✓ Check LSF jobs and output directories:")
    print("  - run.A/Copy_Files_chiplet.0/")
    print("  - run.A/Copy_Files_chip.0/")
    print("  - run.A/Merge_Chiplet_JRDs_chiplet.0/")
    print("  - run.A/DFT_Programming_chiplet.0/")
    print("  - run.A/Gen_Fuse_Buffers_chiplet.0/")
    print("  - run.A/BuildCollaterals_chiplet.0/")
    print("  - run.A/BuildCollaterals_chip.0/")
    print("=" * 80)

def run_all_phases_orchestrator():
    """Orchestrator: Run all phases in separate subprocesses"""
    logMsg("=" * 80)
    logMsg("JTAG FULL FLOW TEST - Three Phase Execution")
    logMsg("=" * 80)
    logMsg("Phase 1: Architecture Planning")
    logMsg("Phase 2: Network Generation")
    logMsg("Phase 3: Collaterals Generation")
    logMsg("=" * 80)
    logMsg("NOTE: Each phase runs in a separate subprocess to isolate sys.exit() calls")
    logMsg("=" * 80)
    
    create_darvin_graph()
    
    errors = []
    phases = ["phase1", "phase2", "phase3"]
    
    for i, phase in enumerate(phases, 1):
        logMsg(f"\n[{i}/{len(phases)}] Launching subprocess for {phase}...")
        
        # Launch THIS SAME SCRIPT as a subprocess
        result = subprocess.run(
            [sys.executable, __file__, phase],
            cwd=str(run_dir),
            capture_output=False,
            text=True
        )
        
        if result.returncode != 0:
            logMsg(f"✗ {phase.upper()} FAILED with exit code {result.returncode}")
            errors.append(f"{phase} failed")
            break
        else:
            logMsg(f"✓ {phase.upper()} subprocess completed successfully")
    
    # Final summary
    print("\n" + "=" * 80)
    print("FINAL SUMMARY\n")
    
    if errors:
        print(f"✗ {len(errors)} phase(s) failed:")
        for error in errors:
            print(f"  - {error}")
        sys.exit(1)
    else:
        print("✓ ALL PHASES COMPLETED SUCCESSFULLY!")
        sys.exit(0)


if __name__ == "__main__":
    run_dir.mkdir(parents=True, exist_ok=True)
    
    if len(sys.argv) > 1:
        # WORKER MODE: Run a specific phase (called from subprocess)
        phase = sys.argv[1]
        os.chdir(run_dir)
        
        if phase == "phase1":
            asyncio.run(run_jtag_flow())
        elif phase == "phase2":
            asyncio.run(run_jtag_flow_network())
        elif phase == "phase3":
            asyncio.run(run_jtag_flow_collaterals())
        else:
            logMsg(f"ERROR: Unknown phase '{phase}'")
            sys.exit(1)
    else:
        # ORCHESTRATOR MODE: Run all three phases in subprocesses
        run_all_phases_orchestrator()
