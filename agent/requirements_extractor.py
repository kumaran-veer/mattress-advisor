"""LLM extraction of the CURRENT customer message only (not a state merge).

Changes from previous iterations:
[FIX 1] Material scope registry.
[FIX 2] Multiple attributes + conservative hard/soft classification.
[FIX 3] Distinguish explicit preference/constraint from inferred need.
[FIX 4] Validate attribute/operator/value compatibility.
[TEST 3] Preserve vague relative firmness instead of strict exclusions.
[DATE] LLM extracts raw date only; date_resolver owns interpretation.
"""
from __future__ import annotations

import os
from pathlib import Path
from datetime import date
from typing import Any, Literal

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parents[1] / '.env')

ATTRIBUTE_REGISTRY: dict[str, dict[str, Any]] = {
    'firmness': {'type': 'string', 'operators': {'eq', 'neq', 'in', 'not_in'}},
    'cooling': {'type': 'string', 'operators': {'eq', 'neq'}},
    'support': {'type': 'string', 'operators': {'eq', 'neq'}},
    'pressure_relief': {'type': 'string', 'operators': {'eq', 'neq'}},
    'motion_isolation': {'type': 'string', 'operators': {'eq', 'neq'}},
    'comfort_layer_material': {'type': 'string', 'operators': {'contains', 'not_contains', 'eq', 'neq'}},
    'material_composition': {'type': 'string', 'operators': {'contains', 'not_contains'}},  # FIX 1
    'coil_type': {'type': 'string', 'operators': {'eq', 'neq'}},
    'coil_count': {'type': 'integer', 'operators': {'eq', 'gte', 'lte', 'gt', 'lt'}},
    'mattress_height': {'type': 'number', 'operators': {'eq', 'gte', 'lte', 'gt', 'lt'}, 'unit': 'inches'},
    'edge_support': {'type': 'string', 'operators': {'eq', 'neq'}},
    'durability': {'type': 'string', 'operators': {'eq', 'neq'}},
    'adjustable_base_compatibility': {'type': 'boolean', 'operators': {'eq', 'neq'}},
}
Operator = Literal['eq', 'neq', 'gte', 'lte', 'gt', 'lt', 'contains', 'not_contains', 'in', 'not_in', 'unspecified']
Importance = Literal['high', 'medium', 'low', 'unspecified']
ConstraintType = Literal['hard', 'soft', 'unspecified']
SourceType = Literal['explicit_preference', 'explicit_constraint', 'inferred_need']


class Preference(BaseModel):
    attribute: str | None = Field(description='Canonical attribute from registry, or null when no justified mapping exists')
    raw_attribute: str = Field(description='Customer wording for the attribute')
    operator: Operator = 'unspecified'
    value: str | int | float | bool | list[str] | None = None
    unit: str | None = None
    importance: Importance = 'unspecified'
    constraint_type: ConstraintType = 'unspecified'
    source_type: SourceType = 'explicit_preference'
    description: str = Field(description='Faithful description of customer intent')
    evidence: str = Field(description='Verbatim excerpt of the current customer message')
    needs_clarification: bool = False
    mapping_status: Literal['mapped', 'unmapped'] = 'unmapped'


class RelativeDateOperation(BaseModel):
    operation: Literal['ADD_DAYS', 'ADD_WEEKS', 'NEXT_WEEKDAY']
    anchor: Literal['REFERENCE_DATE'] = 'REFERENCE_DATE'
    value: int | None = Field(default=None, description='Nonnegative whole-day or whole-week offset; not used for NEXT_WEEKDAY')
    weekday: Literal['MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY', 'SUNDAY'] | None = None


class DeliveryInterpretation(BaseModel):
    expression: str = Field(description='Verbatim substring of current customer message')
    constraint_type: Literal['EXACT', 'LATEST_ACCEPTABLE', 'WINDOW', 'AMBIGUOUS']
    date: str | None = Field(default=None, description='ISO YYYY-MM-DD only when unambiguous')
    start_date: str | None = None
    end_date: str | None = None
    clarification_question: str | None = None
    is_relative: bool = Field(default=False, description='True for timing relative to reference date, e.g. a week from today')
    relative: RelativeDateOperation | None = None


class BrandChoice(BaseModel):
    name: str = Field(description="Approved manufacturer name as listed in the prompt, or empty for CLEAR")
    mode: Literal['ONLY', 'PREFER', 'CLEAR']
    evidence: str = Field(description="Verbatim span of the current customer message")


class ExtractedRequirements(BaseModel):
    size: Literal['twin', 'twin_xl', 'full', 'queen', 'king', 'california_king'] | None = None
    budget: float | None = None
    postal_code: str | None = Field(default=None, description='Full 5-digit US delivery ZIP, preserve leading zeros; never infer location')
    sleep_position: Literal['side', 'back', 'stomach', 'combination'] | None = None
    partner: bool | None = None
    brand_choice: BrandChoice | None = None
    preferences: list[Preference] = Field(default_factory=list)
    delivery: DeliveryInterpretation | None = None
    delivery_date_expression: str | None = Field(default=None, description='Exact delivery date/timing phrase, unnormalized')
    clarification_needed: list[str] = Field(default_factory=list, description='Only non-date clarifications; date resolver handles dates')


SYSTEM_PROMPT = '''You extract requirements from ONLY the current customer message for a mattress advisor.
Do not recommend products, calculate fulfillment, or merge previous session state.

CANONICAL ATTRIBUTE REGISTRY:
{registry}

OBJECTIVE REQUIREMENTS:
- Extract size, maximum budget, full five-digit US delivery ZIP (string, preserve leading zeros), sleep position, and partner when stated.
- Put these objective answers only in their dedicated fields. Do not duplicate them as preferences or clarification needs.
- An explicit statement such as "I like medium firm" is an actionable firmness preference even without a noun. Keep medium-firm distinct from medium and firm.
- A question about a material or feature is educational unless the customer also states a preference or requirement for it.
- Do not infer ZIP from user location. Unknown fields are null.

PREFERENCES AND SPECIFICATIONS:
[FIX 1] Distinguish material_composition (any layer in entire mattress) from comfort_layer_material (specifically comfort layer).
[FIX 2] One utterance may contain MULTIPLE independently filterable attributes. "At least 1000 individually wrapped coils" produces coil_count >= 1000 AND coil_type = individually wrapped.
[FIX 2] "I'd prefer" means soft; "I want" does NOT imply hard; use unspecified if negotiability is unknown. "Must have", "non-negotiable", "will not buy" explicitly indicate hard.
[FIX 3] Observations such as "I get hot at night" may suggest inferred_need for cooling, but do not invent cooling values or thresholds. Explicit desired outcomes such as "I don't want to feel my partner move" are explicit_preference, even if mapped to motion_isolation by inference. Do not mark inferred needs hard.
[TEST 3] Vague relative preferences ("not too firm", "fairly soft", "medium-ish") are NOT exact values, numeric thresholds, or strict exclusions. Preserve the wording in description and evidence, set operator=unspecified and value=null; mark needs_clarification=true when useful. In particular, "not too firm" NEVER means firmness != firm.
- Preserve the user's exact evidence, do not invent specifications, diagnoses, or precision.
- Map only justified canonical attributes. If no mapping exists, use attribute=null, mapping_status=unmapped, preserving raw_attribute and description.
- Keep importance separate from constraint_type; do not automatically make strong preferences hard.
- For numeric values, preserve units and correct comparisons ("at least" = gte).
- Only add non-date clarification needs, and avoid duplicates.

[DATE] LLM DELIVERY INTERPRETATION:
- Interpret delivery timing semantically, including English and French. Return delivery with verbatim expression, constraint_type and ISO date(s).
- "by", "no later than", "au plus tard", "avant le" indicate a latest acceptable deadline; "on" indicates exact date.
- "within seven days" means LATEST_ACCEPTABLE with relative operation ADD_DAYS value=7; "in a week" means ADD_WEEKS value=1.
- For ALL relative timing phrases set is_relative=true and return relative with anchor=REFERENCE_DATE and a supported operation; omit date or ensure it matches deterministic arithmetic. Do not calculate the date yourself.
- "tomorrow" => ADD_DAYS value=1; "in three days" => ADD_DAYS value=3; "dans une semaine" => ADD_WEEKS value=1.
- "next Friday" may be interpreted as the next occurrence of Friday only if context is unambiguous; use NEXT_WEEKDAY weekday=FRIDAY. If "next Friday" could mean Friday of next calendar week, mark AMBIGUOUS instead.
- Relative calendar windows such as "next weekend" are not supported by the operation contract: mark AMBIGUOUS and ask for a specific date or deadline.
- "next Friday" and unclear numeric date formats may be ambiguous: set AMBIGUOUS and provide a clarification question. Never guess.
- A date without a year requires careful interpretation relative to the reference date; when uncertain, ask.
- Preserve delivery_date_expression for backward compatibility; copy the same exact phrase as delivery.expression.
- Do not infer availability or delivery feasibility. Validation and ATP are separate.

Return only structured data. Do not infer unspecified objective requirements.
'''


def validate_preference(p: Preference) -> Preference:
    # FIX 4: fail safely on unrecognized attributes and invalid comparisons.
    definition = ATTRIBUTE_REGISTRY.get(p.attribute or '')
    if definition is None:
        p.attribute = None
        p.mapping_status = 'unmapped'
        p.operator = 'unspecified'
        p.value = None
        p.needs_clarification = True
        return p
    p.mapping_status = 'mapped'
    if p.source_type == 'inferred_need' and p.constraint_type == 'hard':
        p.constraint_type = 'unspecified'

    # TEST 3: don't turn relative firmness into a categorical exclusion.
    if p.attribute == 'firmness' and any(
        phrase in f'{p.raw_attribute} {p.description} {p.evidence}'.lower()
        for phrase in ('not too firm', 'fairly soft', 'medium-ish', 'not overly firm')
    ):
        p.operator = 'unspecified'
        p.value = None
        p.needs_clarification = True
        return p

    if p.operator == 'unspecified':
        p.value = None if p.source_type == 'inferred_need' else p.value
        return p
    if p.operator not in definition['operators']:
        p.operator, p.value, p.needs_clarification = 'unspecified', None, True
        return p
    v = p.value
    kind = definition['type']
    valid_type = (
        (kind == 'integer' and type(v) is int) or
        (kind == 'number' and type(v) in (int, float)) or
        (kind == 'boolean' and type(v) is bool) or
        (kind == 'string' and isinstance(v, str))
    )
    if p.operator in ('in', 'not_in'):
        valid_type = isinstance(v, list) and bool(v) and all(isinstance(x, str) for x in v)
    if p.operator in ('gte', 'lte', 'gt', 'lt'):
        valid_type = type(v) in (int, float) and kind in ('integer', 'number')
    if not valid_type:
        p.operator, p.value, p.needs_clarification = 'unspecified', None, True
    if definition.get('unit') and p.unit and p.unit != definition['unit']:
        p.needs_clarification = True
    return p


async def extract_requirements(customer_message: str, reference_date: date | None = None, *, structured_call=None, previous_question=None) -> dict[str, Any]:
    """Return current-message patch. No date resolution and no state merge."""
    if not customer_message.strip():
        return {}
    registry = '\n'.join(
        f'- {key}: type={value["type"]}; operators={sorted(value["operators"])}'
        for key, value in ATTRIBUTE_REGISTRY.items()
    )
    prompt = SYSTEM_PROMPT.replace('{registry}', registry)
    from agent.brand_preferences import manufacturer_brands
    prompt += ('\nKnown manufacturer brands: ' + ', '.join(manufacturer_brands()) +
               '. Extract an explicitly requested brand as brand_choice, never as a product feature. '
               '“Serta only” or “specifically looking for Serta” is ONLY; “I prefer Serta” is PREFER. '
               'Use CLEAR only when the customer explicitly opens the search to any brand. '
               'Do not extract a brand choice from informational questions.')
    prompt += f'\nRetailer reference date: {(reference_date or date.today()).isoformat()}. Use this for relative dates.'
    messages = [('system', prompt), ('human', customer_message)]
    if previous_question:
        messages = [('system', prompt + '\nUse the preceding advisor question to interpret short answers. '
                     'Extract only facts supplied by the current customer message and preserve its verbatim evidence.'),
                    ('ai', previous_question), ('human', customer_message)]
    if structured_call:
        result = await structured_call(ExtractedRequirements, messages)
    else:
        llm = ChatOpenAI(model=os.getenv('EXTRACTOR_MODEL', 'gpt-4.1-mini'), temperature=0)
        structured = llm.with_structured_output(ExtractedRequirements, method='json_schema')
        result = await structured.ainvoke(messages)
    result.preferences = [validate_preference(p) for p in result.preferences]
    patch = result.model_dump(mode='json', exclude_none=True, exclude_unset=True)
    if choice := patch.pop('brand_choice', None):
        name = choice['name'].strip().upper()
        evidence = choice['evidence'].strip().casefold()
        if evidence and evidence in customer_message.casefold():
            if choice['mode'] == 'CLEAR':
                patch['brand_choice'] = None
            elif name in manufacturer_brands() and name.casefold() in evidence:
                patch['brand_choice'] = {'name': name, 'mode': choice['mode']}
    from .delivery_interpretation import validate_interpretation
    patch = validate_interpretation(customer_message, patch, reference_date or date.today())
    if not patch.get('preferences'):
        patch.pop('preferences', None)
    if not patch.get('clarification_needed'):
        patch.pop('clarification_needed', None)
    return patch
