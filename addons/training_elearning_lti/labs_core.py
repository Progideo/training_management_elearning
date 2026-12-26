"""Contrat Labs v1. Aucun accès ORM ni réseau."""
import hashlib
import json
import re
from xml.etree import ElementTree as ET

BLANK = '''<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
 xmlns:di="http://www.omg.org/spec/BPMN/20100524/DI" id="Definitions" targetNamespace="urn:neopro">
 <process id="Process_1" isExecutable="false"/>
 <di:BPMNDiagram id="Diagram"><di:BPMNPlane id="Plane" bpmnElement="Process_1"/></di:BPMNDiagram>
</definitions>'''


def require(value):
    if not value:
        raise ValueError("Données Labs invalides")


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()


def model(xml):
    require(isinstance(xml, str) and 0 < len(xml.encode()) <= 1000000)
    require(not re.search(r'<!DOCTYPE|<!ENTITY|<\?(?!xml\s)|[\x00]', xml, re.I))
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise ValueError("BPMN illisible") from None
    require(root.tag == '{http://www.omg.org/spec/BPMN/20100524/MODEL}definitions')
    require(root.find('.//{http://www.omg.org/spec/BPMN/20100524/DI}BPMNPlane') is not None)
    for node in root.iter():
        require(node.tag.split('}')[-1].lower() not in
                ('script', 'import', 'extensionelements', 'image', 'foreignobject', 'include', 'iframe'))
        for k, v in node.attrib.items():
            key = k.split('}')[-1].lower()
            require(key not in ('href', 'src', 'style', 'location') and not key.startswith('on'))
            require(not re.match(r'\s*(javascript|data|file):', v, re.I))
    return xml


# Ordre du format v1 produit par Lab._snapshot et Exercise._item. PostgreSQL
# peut réordonner les clés JSONB. Les positions de la liste restent métier.
_FIELDS = ('tool', 'title', 'instructions', 'fallback', 'items')
_ITEM_FIELDS = ('id', 'name', 'brief', 'start', 'alternative', 'resource',
                'tasks', 'lanes', 'gateway', 'svg')


def _ordered(record, fields):
    result = {k: record[k] for k in fields if k in record}
    for k in sorted(record.keys() - result.keys()):
        result[k] = record[k]
    return result


def configuration(data):
    items = data['items']
    require(data['tool'] == 'bpmn' and data['title'].strip() and data['instructions'].strip())
    require(1 <= len(items) <= 20 and len({x['id'] for x in items}) == len(items))
    for item in items:
        require(re.fullmatch('[a-f0-9]{32}', item['id']) and item['name'].strip() and item['brief'].strip())
        require(0 <= item['tasks'] <= 100 and 0 <= item['lanes'] <= 50)
        model(item['start'])
        if item['alternative']:
            model(item['alternative'])
    require(len(json.dumps(data).encode()) <= 4000000)
    result = _ordered(data, _FIELDS)
    result['items'] = [_ordered(item, _ITEM_FIELDS) for item in items]
    return result


def transition(state, op, body, version):
    if op == 'read':
        return state
    require(op in ('save', 'reset') and type(body.get('revision')) is int)
    if body['revision'] != state['revision']:
        raise FileExistsError()
    xml = model(body['xml']) if op == 'save' else None
    return dict(revision=state['revision'] + 1, xml=xml, version=version)
