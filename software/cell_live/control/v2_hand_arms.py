"""The arms as the operator's presses may use them (v2_hand.py: Home and the jog pad): built from the settings with a
floor no move can go below, and with gripper outputs that can only be switched off. No conveyor output is on their lists.
"""

from __future__ import annotations

from typing import Any

from ..dobot_link import dobot_api_loader
from .v2_arm_steps import hover_limits
from .v2_arms import lid_heights, m1_spec, nova_spec, park_joints, tool_direction
from .v2_m1 import ARM_CODES, M1Arm
from .v2_nova import OUTPUT, NovaArm, limits_from

FLOOR_BELOW_MM = 1.0  # the arm's own floor lies this far under its lowest taught height (as v2_arms.build_m1)
HOME_BELOW_MM = 0.5  # Home never goes down: its floor lies this far under the travel height (as the calibration drive)


def z_range(config: Any, key: str, spec: Any) -> tuple[float, float]:
    """(floor, ceiling) of a jog in the robot's mm: from just under the lowest height taught for this arm (its travel
    height while none is taught) up to the M1 Pro's travel height, or the top of the Nova 2's workspace box."""
    taught = nova_spec(config) if key == "nova" else m1_spec(config)
    heights = {} if taught is None else taught.heights
    coloured = [] if key == "nova" else [height for pair in lid_heights(config).values() for height in pair if height is not None]
    lowest = heights["floor"] if "floor" in heights else min([spec.travel_z_mm, *heights.values(), *coloured])
    if key == "nova":
        limits = limits_from(config.value("nova", "workspace_limits_mm"))
        return max(limits[4], lowest - FLOOR_BELOW_MM), limits[5]
    return lowest - FLOOR_BELOW_MM, spec.travel_z_mm


class HandNova(NovaArm):
    """The Nova 2 as these presses may use it: its gripper's outputs can only be switched off."""

    def _refusal(self, command: str) -> str:
        output = OUTPUT.match(command)
        if output is not None and output.group(1) == "ToolDOInstant" and output.group(3).strip() not in ("0", "0.0"):
            return "an arm moved by the operator's presses never switches its gripper on"
        return super()._refusal(command)


def build_nova(service: Any, inputs: Any, log: Any, speed_percent: int, floor_z_mm: float) -> HandNova:
    config = service.config
    limits = limits_from(config.value("nova", "workspace_limits_mm"))
    box = (*limits[:4], max(limits[4], floor_z_mm), limits[5])  # no move below the floor can be sent
    gripper = (int(config.value("v2", "nova_vacuum_tool_do")), int(config.value("v2", "nova_release_tool_do")))
    no_conveyor = {"do": set(), "ao": None, "ao_max_v": None, "stop": {}}
    return HandNova(service.nova_link(), inputs, speed_percent, box, gripper, no_conveyor, float(config.value("control", "move_reply_timeout_s")),
                    log.command, clock=service.clock, park_joints=park_joints(config), tool_direction=tool_direction(config))


def build_m1(service: Any, log: Any, speed_percent: int, floor_z_mm: float) -> M1Arm:
    """grip is left off: its policy lets the gripper's outputs be switched off only (v2_m1.HoverPolicy)."""
    config, limits = service.config, hover_limits(service.config)
    arm = M1Arm(service.link, speed_percent, (limits.reach_min_mm, limits.reach_max_mm), floor_z_mm,
                {int(config.value("dobot", name)): 0 for name in ("vacuum_do", "blow_do")}, int(config.value("dobot", "move_port")),
                float(config.value("control", "move_reply_timeout_s")), log.command, dobot_api_loader(config.path_value("dobot", "api_path")),
                arm_code=ARM_CODES[config.value("v2", "m1_arm_side")])
    arm.tool_r_deg = ((config.raw.get("v2") or {}).get("m1_tool_r_deg") or {}).get("value")
    return arm
