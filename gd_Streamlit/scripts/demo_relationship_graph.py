"""Export a new synthetic graph artifact directory; never open a production DB."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from homenest.graph.relationship_graph import build_relationship_graph
from homenest.graph.relationship_graph_demo import build_relationship_demo


def main():
    parser = argparse.ArgumentParser(description='Xuất Graph NetworkX demo riêng; không ghi database.')
    parser.add_argument('--output', type=Path, default=ROOT/'runtime'/'relationship-graph-demo')
    args = parser.parse_args()
    folder = args.output.resolve()
    # Exclusively create one new artifact directory. Never overwrite a prior run.
    folder.mkdir(parents=True, exist_ok=False)
    dataset = build_relationship_demo()
    graph = build_relationship_graph(dataset['records'], references=dataset['references'], demo=True)
    payload = graph.serialize(max_nodes=10000, max_edges=10000)
    payload.update(dataset_id=dataset['dataset_id'], source='demo')
    for name, value in [('graph.json',payload), ('dataset.json',dataset)]:
        with (folder/name).open('x',encoding='utf-8') as handle:
            json.dump(value,handle,ensure_ascii=False,allow_nan=False,indent=2)
    print(json.dumps({'output':str(folder), 'synthetic':True, 'summary':payload['summary']},ensure_ascii=False))


if __name__ == '__main__':
    main()
