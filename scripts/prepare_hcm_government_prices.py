"""Explicit offline collection/preparation/staging; never activates a price source."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    collect=commands.add_parser('collect')
    collect.add_argument('--output',required=True,type=Path)
    prepare=commands.add_parser('prepare')
    prepare.add_argument('--manifest',required=True,type=Path)
    prepare.add_argument('--output',required=True,type=Path)
    prepare.add_argument('--manual-pdf',type=Path,help='Official original PDF obtained manually; its provenance must still be reviewed.')
    stage=commands.add_parser('stage')
    stage.add_argument('--package',required=True,type=Path)
    stage.add_argument('--database',required=True,type=Path,help='Separate review SQLite; never defaults to the live HomeNest store.')
    stage.add_argument('--actor',required=True)
    args=parser.parse_args()
    if args.command=='collect':
        from homenest.government_land.government_land_collection import collect_sources
        result=collect_sources(args.output)
        print(json.dumps({'manifest':str(args.output/result['manifest_file']),
            'parts_found':result['parts_found'],'parts_downloaded':result['parts_downloaded'],
            'gazette_pages':result['gazette_pages'],'council_pdf_pages':(result.get('council_pdf') or {}).get('page_count'),
            'errors':result['errors']},ensure_ascii=True))
    elif args.command=='prepare':
        from homenest.government_land.government_land_hcm import prepare_package
        result=prepare_package(args.manifest,args.output,manual_pdf=args.manual_pdf)
        print(json.dumps(result,ensure_ascii=True))
    else:
        from homenest.government_land.government_land_hcm import stage_package
        print(json.dumps(stage_package(args.package,args.database,actor=args.actor),ensure_ascii=True))


if __name__=='__main__':
    main()
