#!/usr/bin/env python3
"""
Example: CCVS1 VehicleSpeed -> CyberRT chassis speed_mps validation test.

This script demonstrates end-to-end CAN-to-CyberRT signal mapping validation:
1. Connects to virtual CAN (vcan0) or physical CAN
2. Sets up CyberRT stub (or real CyberRT if Apollo is installed)
3. Defines validation rule: CAN VehicleSpeed (km/h * 0.01) -> CyberRT speed_mps (m/s)
4. Sends test CAN messages with known vehicle speeds
5. Validates that CyberRT chassis channel receives correct m/s values

Usage:
    # With virtual CAN (Linux)
    sudo ip link add dev vcan0 type vcan
    sudo ip link set up vcan0
    
    # Run test
    python test_scenarios/ccvs1_speed_test.py

Expected output:
    [PASS] CCVS1_Speed_Mapping: PASS - CAN=36.0, Bridge=10.0
    [PASS] CCVS1_Speed_Mapping: PASS - CAN=72.0, Bridge=20.0
    [PASS] CCVS1_Speed_Mapping: PASS - CAN=0.0, Bridge=0.0

    Test complete: 3/3 passed (100.0%)
"""

import sys
import time
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.test_orchestrator import TestOrchestrator, TestScenario, ValidationRule
from src.validator.validation_engine import ValidationResult


def main():
    print("=" * 70)
    print("CAN-to-CyberRT Validation Test: CCVS1 VehicleSpeed -> speed_mps")
    print("=" * 70)
    
    # 1. Create orchestrator
    orch = TestOrchestrator()
    
    # 2. Setup CAN (virtual vcan0, fallback to simulation if unavailable)
    print("\n[1/5] Setting up CAN interface...")
    can_ok = orch.setup_can(
        interface="socketcan",
        channel="vcan0",
        bitrate=500000,
        dbc_file="dbc/LQ_CHCAN Matrix_500K_V1.0.dbc" if os.path.exists("dbc/LQ_CHCAN Matrix_500K_V1.0.dbc") else None,
        use_virtual=True
    )
    if not can_ok:
        print("WARNING: CAN setup failed. Test will run in simulation mode.")
    else:
        print("[OK] CAN connected (vcan0)")
    
    # 3. Setup CyberRT bridge (stub mode if Apollo not installed)
    print("\n[2/5] Setting up CyberRT bridge...")
    bridge_ok = orch.setup_bridge(
        bridge_type="cyberrt",
        prefer_stub=True  # Use stub for testing without Apollo
    )
    if bridge_ok:
        print(f"[OK] Bridge initialized")
    
    # 4. Define validation rule
    # CCVS1 (PGN 65265, ID 0x18FEF100) contains VehicleSpeed
    # DBC defines: VehicleSpeed = raw * 0.01 km/h
    # CyberRT chassis: speed_mps = m/s
    # Mapping: km/h * 0.277778 = m/s
    # Rule: abs(can_speed_kmh * 0.277778 - cyber_speed_mps) < 0.1
    print("\n[3/5] Configuring validation rule...")
    rule = ValidationRule(
        name="CCVS1_Speed_Mapping",
        description="Validate CAN VehicleSpeed (km/h) maps to CyberRT speed_mps",
        can_id=0x18FEF100,           # CCVS1 PGN = 65265
        can_signal="VehicleSpeed",   # Signal name in DBC
        can_transform="x * 0.01",     # Convert raw to km/h (DBC scale)
        bridge_type="cyberrt",
        bridge_channel="/drivers/chassis",
        bridge_field="speed_mps",
        expected_relation="formula",
        formula="abs(can * 0.277778 - cyber) < 0.1",  # km/h -> m/s conversion
        tolerance_abs=0.1,           # 0.1 m/s absolute tolerance
        tolerance_rel=0.05,          # 5% relative tolerance
        timeout_sec=5.0
    )
    orch.add_validation_rule(rule)
    print(f"[OK] Rule: {rule.name}")
    print(f"  CAN: ID=0x{rule.can_id:08X}, signal={rule.can_signal}")
    print(f"  Bridge: {rule.bridge_channel}/{rule.bridge_field}")
    print(f"  Formula: {rule.formula}")
    
    # 5. Define test scenario with known data points
    print("\n[4/5] Defining test data points...")
    
    # Test data: VehicleSpeed raw values (in DBC scaled units)
    # DBC scale is 0.01 km/h, so raw 3600 = 36.0 km/h
    test_data = [
        (3600, 10.0, "36 km/h -> 10.0 m/s"),      # Low speed
        (7200, 20.0, "72 km/h -> 20.0 m/s"),      # Medium speed
        (0, 0.0, "0 km/h -> 0.0 m/s"),            # Stop
        (18000, 50.0, "180 km/h -> 50.0 m/s"),    # High speed
    ]
    
    can_messages = []
    for raw_value, expected_mps, desc in test_data:
        can_messages.append({
            "id": 0x18FEF100,
            "signals": {"VehicleSpeed": raw_value},
            "repeat": 3,           # Send 3 times for stability
            "interval": 0.1,       # 100ms between repeats
        })
        print(f"  {desc}: raw={raw_value}, expected_mps={expected_mps}")
    
    scenario = TestScenario(
        name="CCVS1_Speed_Test",
        description="Verify VehicleSpeed from CCVS1 maps correctly to chassis speed_mps",
        can_messages=can_messages,
        bridge_type="cyberrt",
        listen_channel="/drivers/chassis",
        listen_field="speed_mps",
        pre_delay_sec=1.0,     # Wait for system stabilization
        post_delay_sec=3.0,    # Wait for bridge response
        send_interval_sec=0.5, # 500ms between different speed points
    )
    
    # Progress callback
    def on_progress(stage, msg):
        print(f"  [{stage}] {msg}")
    
    orch.set_progress_callback(on_progress)
    
    # 6. Run test
    print("\n[5/5] Executing test scenario...")
    print("-" * 70)
    
    report = orch.run_scenario(scenario)
    
    # 7. Results
    print("-" * 70)
    print("\n=== TEST RESULTS ===")
    
    summary = report.get('summary', {})
    total = summary.get('total', 0)
    passed = summary.get('passed', 0)
    failed = summary.get('failed', 0)
    timeout = summary.get('timeout', 0)
    error = summary.get('error', 0)
    pass_rate = summary.get('pass_rate', 0)
    
    print(f"Total checks:   {total}")
    print(f"Passed:         {passed}")
    print(f"Failed:         {failed}")
    print(f"Timeout:        {timeout}")
    print(f"Error:          {error}")
    print(f"Pass rate:      {pass_rate:.1f}%")
    
    # Detailed records
    print("\n=== DETAILED RECORDS ===")
    for rec in report.get('records', []):
        status = "[PASS] PASS" if rec['result'] == 'PASS' else \
                 "[FAIL] FAIL" if rec['result'] == 'FAIL' else \
                 "[TIMEOUT] TIMEOUT" if rec['result'] == 'TIMEOUT' else \
                 "💥 ERROR"
        
        print(f"\n{status} | {rec['rule']}")
        print(f"  CAN value:     {rec['can_value']}")
        print(f"  Bridge value:  {rec['bridge_value']}")
        print(f"  Expected:      {rec['expected']}")
        print(f"  Actual:        {rec['actual']}")
        
        details = rec.get('details', {})
        latency = details.get('latency_ms')
        if latency is not None:
            print(f"  Latency:       {latency:.2f} ms")
        if rec['error']:
            print(f"  Error:         {rec['error']}")
    
    # Export
    output_file = "test_report_ccvs1_speed.csv"
    if orch.export_report(output_file, "csv"):
        print(f"\n[OK] Report exported: {output_file}")
    
    # Cleanup
    orch.cleanup()
    
    # Exit code
    if failed > 0 or error > 0:
        print(f"\n[FAIL] TEST FAILED ({failed + error} failures)")
        return 1
    else:
        print(f"\n[PASS] ALL TESTS PASSED")
        return 0


if __name__ == "__main__":
    sys.exit(main())
