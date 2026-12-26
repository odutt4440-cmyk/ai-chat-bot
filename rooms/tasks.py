"""
rooms/tasks.py — Running task dataclass.
"""
from __future__ import annotations

import asyncio
import dataclasses


@dataclasses.dataclass
class RunningTask:
    task: asyncio.Task
    pause_event: asyncio.Event     # set = running, cleared = paused
    stop_flag: bool = False
