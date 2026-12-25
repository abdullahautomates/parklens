"""Match transcribed requests to the campus catalog and the visible question.

This layer interprets real provider transcripts; it never supplies a transcript.
"""
import re
import unicodedata
from difflib import SequenceMatcher

ALIASES = {
    'thad_cochran_center': ('thad cochran center', 'thad cochran centre', 'thad cochran',
                            'cochran center', 'cochran centre', 'cochran',
                            'thad cochran lot', 'student union', 'cook union', 'union'),
    'cook_library': ('cook library', 'cook', 'r c cook library'),
    'payne_center': ('payne center', 'payne centre', 'pain center', 'payne'),
}
FILLER = set('where should i can could would you please park parking near at to take me go '
             'headed heading want like the a for find is lot need get give directions drive '
             'am im going help lets let s today my destination'.split())


def normalize(text):
    text = unicodedata.normalize('NFKD', str(text)).encode('ascii', 'ignore').decode().lower()
    text = re.sub(r"[^a-z0-9]+", ' ', text)
    return ' '.join(text.split())


def resolve_destination(text, catalog=None):
    catalog = catalog or ALIASES
    words = normalize(text)
    if not words:
        return None
    candidates = {}
    for key in catalog:
        names = list(ALIASES.get(key, ()))
        item = catalog[key]
        if isinstance(item, dict):
            names.extend([item.get('name', ''), item.get('short', '')])
        normalized_names = {normalize(name) for name in names if name}
        score = 0.0
        for name in normalized_names:
            if re.search(r'\b' + re.escape(name) + r'\b', words):
                score = 1.0
        # Permit small transcription/spelling variations in the actual name.
        # Match n-grams, never the entire request against a short magic phrase.
        meaningful = [token for token in words.split() if token not in FILLER]
        for name in normalized_names:
            target = name.replace(' ', '')
            if len(target) < 5:
                continue
            for size in range(1, min(4, len(meaningful)) + 1):
                for start in range(len(meaningful) - size + 1):
                    fragment = ''.join(meaningful[start:start + size])
                    if abs(len(fragment) - len(target)) > max(2, len(target) // 4):
                        continue
                    similarity = SequenceMatcher(None, fragment, target).ratio()
                    # Short names need stronger evidence than full building names.
                    threshold = .89 if len(target) <= 7 else .85
                    if similarity >= threshold:
                        score = max(score, similarity)
        if score:
            candidates[key] = score
    ranked = sorted(candidates.items(), key=lambda item: item[1], reverse=True)
    if not ranked:
        return None
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < .12:
        return None
    return ranked[0][0]


def resolve_class_choice(text):
    words = normalize(text)
    if not words:
        return None
    # Natural negative answers take priority over polite/positive filler.
    if re.search(r"\b(?:not now|no thanks|no thank you|somewhere else|another destination|choose somewhere|change (?:my |the )?destination|open (?:the )?dashboard|go to (?:the )?dashboard|don t (?:want|go)|do not (?:want|go))\b", words):
        return False
    if re.match(r'^(?:no|nope|nah)\b', words):
        return False
    if re.search(r'\b(?:yes|yeah|yep|yup|sure|absolutely|okay|ok|let s go|lets go|head to class|go to (?:my |the )?class|take me to (?:my |the )?class)\b', words):
        return True
    return None


def interpret_request(text, catalog, demo_class, context=None):
    """Interpret a turn against the question, destination, and selected lot on screen."""
    context = context or {}
    if isinstance(context, str):
        context = {'screen': context}
    if not isinstance(context, dict):
        context = {}
    words = normalize(text)
    explicit = resolve_destination(text, catalog)
    if re.search(r'\b(?:cancel|stop|never mind|nevermind|(?:don t|do not) (?:open|navigate|start|take|go))\b', words):
        return {'action': 'cancel'}
    if re.search(r'\b(?:show|open|go to) (?:the )?vision (?:view|dashboard)\b', words):
        return {'action': 'vision'}
    if resolve_class_choice(text) is False:
        return {'action': 'dashboard'}
    current = context.get('destination_id')
    if not isinstance(current, str) or current not in catalog:
        current = None
    route = re.search(r'\b(?:google maps|open maps|start navigation|navigate|directions|take me there|go there|let s go|lets go)\b', words)
    preview = re.search(r'\b(?:preview|show|open) (?:the |a |my )?(?:demo )?(?:route|map)\b', words)
    named_greene = bool(re.search(r'\bgreen(?:e)? (?:parking )?lot\b', words))
    if route or preview or (named_greene and re.search(r'\b(?:take|go|drive|open)\b', words)):
        destination = explicit or current
        if not destination:
            return {'error': 'Choose a destination or say Yes to your class first, then ask to open Google Maps.'}
        lot_id = context.get('lot_id') if not explicit or explicit == current else None
        if named_greene:
            lot_id = 'thad_cochran'
        return {'action': 'open_maps' if route or named_greene else 'preview_route',
                'destination_id': destination, 'lot_id': lot_id}
    if re.search(r'\b(?:repeat|say (?:that|it) again|which lot|what did you recommend)\b', words) and current:
        return {'action': 'repeat', 'destination_id': current, 'lot_id': context.get('lot_id')}
    if explicit:
        return {'action': 'destination', 'destination_id': explicit}
    screen = context.get('screen')
    answering_class = screen in {'class_prompt', 'class_confirmation'} and bool(demo_class)
    if answering_class:
        # Do not accept a fabricated client destination; use the displayed class ID.
        class_id = context.get('class_id')
        if class_id and class_id != demo_class['id']:
            return {'error': 'Your class prompt changed. Please try again.'}
        choice = resolve_class_choice(text)
        if choice is False:
            return {'action': 'dashboard'}
        if choice is True:
            return {'action': 'go_to_class', 'destination_id': demo_class['destination_id']}
    return {'error': 'Try “Yes” for your class, or name a destination.' if answering_class
            else 'Which destination? Try Thad Cochran Center, Cook Library, or Payne Center.'}
