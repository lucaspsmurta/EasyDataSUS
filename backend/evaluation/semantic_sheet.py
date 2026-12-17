"""Build a standalone, offline SQL review form for the paired experiments."""
import json
from pathlib import Path


def read(name):
    return json.loads((Path('experimentos') / name).read_text(encoding='utf-8'))


def main():
    reference = read('referencias_68_estruturadas_v2.json')
    rows = [{'id': item['id'], 'original': item['original_question'], 'question': item['question'],
             'sql': item['reference_sql']} for item in reference['cases']]
    rows.sort(key=lambda item: item['id'])
    runs = {}
    for label, filename in [('A', 'acuracia_qwen_estruturado_v11_r1.json'),
                            ('B', 'refinamento_qwen_68_v11_r2.json')]:
        run = read(filename)
        if run['reference_sha256'] != reference['integrity_sha256'] or not run['snapshot_unchanged']:
            raise ValueError(filename)
        runs[label] = {'name': filename, 'results': [dict(id=item['id'], response={
            key: item['response'].get(key) for key in ('sql', 'success', 'question', 'refined_question')
        }) for item in run['results']]}
    content = json.dumps([rows, runs, reference['integrity_sha256']], ensure_ascii=False).replace('<', r'\u003c')
    template = Path(__file__).with_name('semantic_sheet.html').read_text(encoding='utf-8')
    Path('experimentos/revisao_semantica_v11.html').write_text(template.replace('/*DATA*/', content), encoding='utf-8')


if __name__ == '__main__':
    main()
