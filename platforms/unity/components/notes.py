"""
=============================================================================
NOTES PROCESSOR  (WEIGHT = 900)

Handles:  nothing (emit only)
Emits:    EditorCommentComponent, EditorTagComponent

Writes on an object's entity what the converter could make nothing of
(``platforms.unity.unconverted``): a note listing the Unity components that
had no counterpart, and the object's Unity tag. Runs after every other
processor, so its components come last in the Inspector.
=============================================================================
"""

from typing import Dict, List

from platforms.unity.unconverted import note_component, tag_component

from .base import ComponentProcessor, ProcessingContext


class NotesProcessor(ComponentProcessor):
    """
    Emit phase:
      ``component_data["unconverted"]`` (lines) -> the Comment component;
      ``component_data["tag"]``                 -> the Tag component.
    """

    WEIGHT  = 900
    HANDLES: List[str] = []
    EMITS   = ['EditorCommentComponent', 'EditorTagComponent']

    def emit(self, go, entity: Dict, ctx: ProcessingContext) -> List[str]:
        lines = go.component_data.get("unconverted")
        if lines:
            entity['Components']['EditorCommentComponent'] = note_component(ctx.generate_component_id(), lines)
            ctx.stats["Notes"] = ctx.stats.get("Notes", 0) + 1

        tag = go.component_data.get("tag")
        if tag:
            entity['Components']['EditorTagComponent'] = tag_component(ctx.generate_component_id(), tag)
        return []
