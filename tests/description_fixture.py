"""Valid, already-paid visual descriptions for local catalogue fixtures; never calls a model."""
import json
from local_db import sql


def describe_fixture(image_id):
    description = {
        'sections': {key: 'Fixture photograph.' for key in (
            'summary', 'subject_type', 'subject_appearance', 'people', 'environment',
            'viewpoint', 'light', 'technique', 'rendering', 'uncertainties')},
        'indications': {key: {'applies': False, 'reason': 'Fixture observation.'} for key in (
            'museum_or_catalog', 'unique_or_famous', 'recognizable_background')},
        'model': 'fake', 'created_at': '2026-11-28T00:00:00Z', 'base_context': 'fixture',
    }
    sql("UPDATE images SET visual_description='" + json.dumps(description).replace("'", "''") +
        "' WHERE id='" + image_id + "' AND origin='REAL'")
