"""Snapshot-bound block plan/apply over report_contract and agent_readonly.

Plan is read-only. Only the explicit apply command commits report.md, through
the same lock, backup and atomic replacement used by the editor.
"""
from __future__ import annotations
from file_io import digest as sha, write_new, IncompleteOutputError
from asset_validation import check_image, clean_asset_name
import argparse,base64,difflib,json,sys
from pathlib import Path
from report_contract import analyze
from agent_readonly import project
from project_workspace import is_link
from project_commit import report_lock,commit_report_locked
from asset_paths import asset_file

SCHEMA='hrs-block-plan-v1'

class BlockCommandError(ValueError):
    def __init__(self,message,*,diagnostics=None):
        super().__init__(message)
        self.diagnostics=diagnostics

def _reject_candidate(after_ir):
    from fast_preflight import enrich_diagnostics
    enriched=enrich_diagnostics(after_ir['diagnostics'])
    codes=','.join(d['code'] for d in after_ir['diagnostics'])
    hints=[d['fix_hint'] for d in enriched if d.get('fix_hint')]
    suffix=(' — '+'; '.join(dict.fromkeys(hints))) if hints else ''
    raise BlockCommandError('Candidate rejected: '+codes+suffix,diagnostics=enriched)

def source_path(source):
    source=Path(source)
    if source.is_dir():source=source/'report.md'
    if is_link(source) or is_link(source.parent):raise BlockCommandError('Source must be a regular project file')
    return source.resolve(strict=True)

def resource_snapshot(folder,resources):
    root=folder/'assets';result={}
    if is_link(root):raise BlockCommandError('Assets directory may not be a link')
    for resource in sorted(set(resources)):
        if not resource.startswith('assets/'):raise BlockCommandError('Invalid asset path')
        name=clean_asset_name(resource[7:]);path=asset_file(root,name)
        if is_link(path) or not path.is_file():raise BlockCommandError('MISSING_ASSET: '+resource)
        data=path.read_bytes();check_image(path.suffix.lower(),data)
        result[resource]=sha(data)
    return result

def _resolve_single_edit(text,ir,expected,replacement,*,object_id=None,index=None,section=None,section_index=None,operation='replace'):
    if operation=='table-patch' and isinstance(replacement,dict):
        replacement=json.dumps(replacement,ensure_ascii=False)
    if not isinstance(replacement,str) or len(replacement.encode('utf8'))>10*1024*1024:
        raise BlockCommandError('Replacement must be UTF-8 text up to 10 MiB')
    if sum(value is not None for value in (object_id,index,section,section_index)) != 1:
        raise BlockCommandError('Select one ID, block index, section path or section index')
    if section is not None or section_index is not None or operation in ('append','prepend','replace-body'):
        if index is not None:
            raise BlockCommandError('Use section_index for a section, not a block index')
        from section_operations import locate, edit
        target = locate(ir, section, section_id=object_id, section_index=section_index, expected_sha256=expected)
        a,b,formatted = edit(text,target,replacement,operation)
    else:
        found=project(ir,'get' if object_id is not None else 'get-block',object_id=object_id,block_index=index,expected_sha256=expected)
        if not found.get('found'):raise BlockCommandError(found['lookupStatus'])
        block=found['block'];a,b=block['start'],block['end']
        if operation=='insert-before':b=a;formatted=replacement
        elif operation=='insert-after':a=b;formatted=replacement
        elif operation=='table-patch':
            from table_operations import apply_table_patch
            newline='\r\n' if '\r\n' in text else '\n'
            formatted=apply_table_patch(block,replacement,newline=newline)
        elif operation=='replace':formatted=replacement
        else:raise BlockCommandError('Unsupported candidate operation')
    meta = {'id':object_id, 'index':index, 'offset_unit':'utf16', 'start':a, 'end':b}
    if section is not None:
        meta['section'] = section
    if section_index is not None:
        meta['section_index'] = section_index
    return a,b,formatted,meta

def _verify_table_boundaries(ir, expected):
    """A patch must still own exactly its table after parsing the surrounding document."""
    if not expected:return
    actual={block['start']:block['source'] for block in ir['blocks']
            if block['type']=='table' and block['start'] in expected}
    if actual!=expected:
        raise BlockCommandError('表格修改改变了 Markdown 块的边界，请保留相邻段落之间的空行')


def plan(source,expected,replacement,*,object_id=None,index=None,section=None,section_index=None,operation='replace'):
    source=source_path(source);raw=source.read_bytes();text=raw.decode('utf8')
    if not expected:raise BlockCommandError('MISSING_SNAPSHOT_PRECONDITION')
    if expected!=sha(raw):raise BlockCommandError('STALE_SNAPSHOT')
    ir=analyze(text,assets=source.parent/'assets')
    original_replacement=json.dumps(replacement,ensure_ascii=False) if (operation=='table-patch' and isinstance(replacement,dict)) else replacement
    a,b,replacement,target_meta=_resolve_single_edit(text,ir,expected,original_replacement,object_id=object_id,index=index,section=section,section_index=section_index,operation=operation)
    utf16=text.encode('utf-16-le');prefix=utf16[:a*2].decode('utf-16-le');suffix=utf16[b*2:].decode('utf-16-le')
    candidate=(prefix+replacement+suffix).encode('utf8')
    if len(candidate)>10*1024*1024:raise BlockCommandError('Candidate exceeds the existing 10 MiB source limit')
    after=analyze(candidate.decode('utf8'),assets=source.parent/'assets')
    if operation=='table-patch':
        _verify_table_boundaries(after,{a:replacement})
    if not project(after)['sourceContractValid']:
        _reject_candidate(after)
    assets=resource_snapshot(source.parent,ir['assets']+after['assets'])
    if source.read_bytes()!=raw:raise BlockCommandError('STALE_SNAPSHOT')
    diff=''.join(difflib.unified_diff(text.splitlines(True),candidate.decode('utf8').splitlines(True),fromfile='report.md',tofile='candidate.md'))
    replacement_raw=original_replacement.encode('utf8')
    return {'schema':SCHEMA,'source':str(source),'ok':True,'operation':'dry-run:'+operation,
        'source_sha256':sha(raw),'candidate_sha256':sha(candidate),
        'target':target_meta,
        'unchanged_prefix_sha256':sha(prefix.encode('utf8')),'unchanged_suffix_sha256':sha(suffix.encode('utf8')),
        'replacement_b64':base64.b64encode(replacement_raw).decode('ascii'),'replacement_sha256':sha(replacement_raw),
        'asset_hashes':assets,'original_unchanged':True,'diagnostics':after['diagnostics'],'diff':diff},candidate

def plan_batch(source,expected,operations):
    """Plan multiple disjoint block/section edits atomically against one source_sha256."""
    source=source_path(source);raw=source.read_bytes();text=raw.decode('utf8')
    if not expected:raise BlockCommandError('MISSING_SNAPSHOT_PRECONDITION')
    if expected!=sha(raw):raise BlockCommandError('STALE_SNAPSHOT')
    if isinstance(operations,dict) and isinstance(operations.get('operations'),list):
        operations=operations['operations']
    if not isinstance(operations,list) or not operations or len(operations)>200:
        raise BlockCommandError('Batch plan requires 1..200 operations')
    ir=analyze(text,assets=source.parent/'assets')
    normalized_ops=[];resolved=[]
    for idx,item in enumerate(operations):
        if not isinstance(item,dict):raise BlockCommandError(f'Operation #{idx} must be a JSON object')
        oid=item.get('id');bidx=item.get('index');sec=item.get('section')
        op=item.get('operation','replace');rep=item.get('patch') if (op=='table-patch' and 'patch' in item and 'text' not in item) else item.get('text')
        if op=='table-patch' and isinstance(rep,dict):
            rep=json.dumps(rep,ensure_ascii=False)
        if bidx is not None and (isinstance(bidx,bool) or not isinstance(bidx,int)):
            raise BlockCommandError(f'Operation #{idx} index must be an integer')
        a,b,formatted,tmeta=_resolve_single_edit(text,ir,expected,rep,object_id=oid,index=bidx,section=sec,section_index=item.get('section_index'),operation=op)
        normalized = {'id':oid, 'index':bidx, 'section':sec, 'operation':op, 'text':rep}
        if 'section_index' in tmeta:
            normalized['section_index'] = tmeta['section_index']
        normalized_ops.append(normalized)
        resolved.append({'order':idx,'a':a,'b':b,'formatted':formatted,'operation':op,'target':tmeta})
    sorted_edits=sorted(resolved,key=lambda e:(e['a'],e['b'],e['order']))
    for prev,curr in zip(sorted_edits,sorted_edits[1:]):
        if prev['b']>curr['a'] or (prev['a']==curr['a'] and prev['b']==curr['b']):
            raise BlockCommandError('OVERLAPPING_OPERATIONS: batch operations must target non-overlapping UTF-16 ranges')
    utf16=text.encode('utf-16-le');chunks=[];unchanged_hashes=[];cursor=0
    table_ranges={};delta=0
    verify_tables=any(e['operation']=='table-patch' for e in sorted_edits)
    for edit_item in sorted_edits:
        seg=utf16[cursor*2:edit_item['a']*2].decode('utf-16-le')
        unchanged_hashes.append(sha(seg.encode('utf8')))
        chunks.append(seg);chunks.append(edit_item['formatted'])
        if verify_tables:
            if edit_item['operation']=='table-patch':
                table_ranges[edit_item['a']+delta]=edit_item['formatted']
            delta+=len(edit_item['formatted'].encode('utf-16-le'))//2-(edit_item['b']-edit_item['a'])
        cursor=edit_item['b']
    tail=utf16[cursor*2:].decode('utf-16-le')
    unchanged_hashes.append(sha(tail.encode('utf8')));chunks.append(tail)
    candidate=''.join(chunks).encode('utf8')
    if len(candidate)>10*1024*1024:raise BlockCommandError('Candidate exceeds the existing 10 MiB source limit')
    after=analyze(candidate.decode('utf8'),assets=source.parent/'assets')
    _verify_table_boundaries(after,table_ranges)
    if not project(after)['sourceContractValid']:
        _reject_candidate(after)
    assets=resource_snapshot(source.parent,ir['assets']+after['assets'])
    if source.read_bytes()!=raw:raise BlockCommandError('STALE_SNAPSHOT')
    diff=''.join(difflib.unified_diff(text.splitlines(True),candidate.decode('utf8').splitlines(True),fromfile='report.md',tofile='candidate.md'))
    ops_raw=json.dumps(normalized_ops,ensure_ascii=False,separators=(',',':')).encode('utf8')
    return {'schema':SCHEMA,'source':str(source),'ok':True,'operation':'dry-run:batch',
        'source_sha256':sha(raw),'candidate_sha256':sha(candidate),
        'target':{'batch':True,'count':len(normalized_ops),'offset_unit':'utf16',
                  'ranges':[{'operation':e['operation'],**e['target']} for e in sorted_edits]},
        'unchanged_segments_sha256':unchanged_hashes,
        'operations_b64':base64.b64encode(ops_raw).decode('ascii'),'operations_sha256':sha(ops_raw),
        'asset_hashes':assets,'original_unchanged':True,'diagnostics':after['diagnostics'],'diff':diff},candidate

def write_plan(output,result,candidate,*,candidate_path=None):
    output=Path(output).resolve();candidate_path=Path(candidate_path).resolve() if candidate_path else output.with_suffix('.candidate.md')
    if output==candidate_path or output.exists() or candidate_path.exists():raise BlockCommandError('Plan and candidate outputs must be new paths')
    if candidate_path.parent!=output.parent:raise BlockCommandError('Keep the plan and its candidate in the same directory')
    output.parent.mkdir(parents=True,exist_ok=True)
    if result.get('schema')!=SCHEMA or sha(candidate)!=result['candidate_sha256']:raise BlockCommandError('Invalid plan candidate')
    payload={**result,'candidate':candidate_path.name};body=(json.dumps(payload,ensure_ascii=False,indent=2)+'\n').encode('utf8')
    created=[]
    try:
        for path,data in ((candidate_path,candidate),(output,body)):
            write_new(path,data);created.append(path)
    except BaseException as error:
        remaining=list(getattr(error,'incomplete_outputs',[]))
        for path in created:
            try:path.unlink(missing_ok=True)
            except OSError:remaining.append(path)
        if remaining:raise IncompleteOutputError(remaining,error) from error
        raise
    return {'ok':True,'operation':'plan','plan':str(output),'plan_sha256':sha(body),'candidate':str(candidate_path),
        'source_sha256':result['source_sha256'],'candidate_sha256':sha(candidate),'original_unchanged':True,'diff':result['diff']}

def apply_plan(plan_path,expected_plan_sha256):
    path=Path(plan_path).resolve(strict=True);body=path.read_bytes()
    if not expected_plan_sha256 or sha(body)!=expected_plan_sha256:raise BlockCommandError('PLAN_CHANGED: use the reviewed plan SHA-256')
    data=json.loads(body.decode('utf8'))
    if not isinstance(data,dict) or data.get('schema')!=SCHEMA:raise BlockCommandError('Unsupported block plan schema')
    if not isinstance(data.get('target'),dict) or not isinstance(data.get('operation'),str) or not data['operation'].startswith('dry-run:'):
        raise BlockCommandError('Invalid plan target or operation')
    source=source_path(data['source'])
    if source.name!='report.md':raise BlockCommandError('Apply only accepts an HRS project report.md')
    filename=data.get('candidate')
    if not isinstance(filename,str) or Path(filename).name!=filename or '/' in filename or '\\' in filename:raise BlockCommandError('Invalid candidate filename')
    candidate_file=path.parent/filename
    if is_link(candidate_file):raise BlockCommandError('Candidate must be a regular file')
    candidate=candidate_file.read_bytes()
    if sha(candidate)!=data['candidate_sha256']:raise BlockCommandError('CANDIDATE_CHANGED')
    is_batch=(data['operation']=='dry-run:batch')
    if is_batch:
        ops_raw=base64.b64decode(data.get('operations_b64',''),validate=True)
        if sha(ops_raw)!=data.get('operations_sha256'):raise BlockCommandError('PLAN_SCOPE_CHANGED: operations changed')
        batch_ops=json.loads(ops_raw.decode('utf8'))
    else:
        replacement=base64.b64decode(data['replacement_b64'],validate=True)
        if sha(replacement)!=data['replacement_sha256']:raise BlockCommandError('PLAN_SCOPE_CHANGED: replacement changed')
    with report_lock(source.parent):
        # Re-locate using current IR, not the old coordinates in the JSON.
        if is_batch:
            verified,rebuilt=plan_batch(source,data['source_sha256'],batch_ops)
        else:
            target=data['target'];operation=data['operation'].removeprefix('dry-run:')
            verified,rebuilt=plan(source,data['source_sha256'],replacement.decode('utf8'),object_id=target['id'],index=target['index'],section=target.get('section'),section_index=target.get('section_index'),operation=operation)
        if data.get('asset_hashes')!=verified['asset_hashes']:raise BlockCommandError('ASSET_CHANGED: referenced resources changed after planning')
        if any(data.get(key)!=value for key,value in verified.items()) or rebuilt!=candidate:
            raise BlockCommandError('PLAN_SCOPE_CHANGED: candidate is not the declared block edit')
        # Recheck the artifact after reading resources, before the original commit.
        if path.read_bytes()!=body or candidate_file.read_bytes()!=candidate:raise BlockCommandError('PLAN_CHANGED during apply')
        backup=commit_report_locked(source.parent,candidate,data['source_sha256'])
    return {'ok':True,'operation':'apply','source':str(source),'source_sha256':sha(candidate),
        'previous_sha256':data['source_sha256'],'backup':str(backup) if backup else None,'updated':backup is not None,
        'target':verified['target'],'outside_range_unchanged':True,'assets_written':0,'conversion_model_api_calls':0}

def main(argv=None):
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf8')
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('plan');p.add_argument('source',type=Path)
    target=p.add_mutually_exclusive_group(required=False)
    target.add_argument('--id');target.add_argument('--index',type=int);target.add_argument('--section',action='append',help='Exact heading title; repeat for a parent/child path')
    target.add_argument('--section-index',type=int,help='Section ordinal from read sections on this snapshot')
    p.add_argument('--expect-sha256',required=True)
    text_src=p.add_mutually_exclusive_group(required=False)
    text_src.add_argument('--text-file',type=Path,help='UTF-8 replacement text file for single edit')
    text_src.add_argument('--stdin',action='store_true',help='Read UTF-8 replacement text from stdin for single edit')
    text_src.add_argument('--ops-file',type=Path,help='JSON file listing batch operations [{id|index|section|section_index, operation, text}, ...]')
    text_src.add_argument('--ops-stdin',action='store_true',help='Read batch operations JSON from stdin')
    p.add_argument('--operation',choices=('replace','insert-before','insert-after','append','prepend','replace-body','table-patch'),default='replace')
    p.add_argument('--output',type=Path,required=True)
    a=sub.add_parser('apply');a.add_argument('plan',type=Path);a.add_argument('--expect-plan-sha256',required=True)
    args=parser.parse_args(argv)
    try:
        if args.command=='plan':
            has_single_target=any(v is not None for v in (args.id,args.index,args.section,args.section_index))
            if args.ops_file or args.ops_stdin:
                if has_single_target:raise BlockCommandError('Cannot combine --ops-file/--ops-stdin with single-target selectors')
                ops_raw=args.ops_file.read_bytes().decode('utf8') if args.ops_file else sys.stdin.buffer.read().decode('utf8')
                result,candidate=plan_batch(args.source,args.expect_sha256,json.loads(ops_raw))
            else:
                if not has_single_target:raise BlockCommandError('Specify --id, --index, --section or --section-index (or use --ops-file/--ops-stdin for batch)')
                if not args.text_file and not args.stdin:raise BlockCommandError('Specify --text-file or --stdin')
                rep_text=args.text_file.read_bytes().decode('utf8') if args.text_file else sys.stdin.buffer.read().decode('utf8')
                result,candidate=plan(args.source,args.expect_sha256,rep_text,object_id=args.id,index=args.index,section=args.section,section_index=args.section_index,operation=args.operation)
            result=write_plan(args.output,result,candidate)
        else:result=apply_plan(args.plan,args.expect_plan_sha256)
        print(json.dumps(result,ensure_ascii=False));return 0
    except (ValueError,OSError,KeyError,TypeError) as error:
        payload={'ok':False,'operation':args.command,'code':getattr(error,'code','BLOCK_COMMAND_FAILED'),
            'error':str(error),
            **({'diagnostics':error.diagnostics} if getattr(error,'diagnostics',None) else {}),
            **({'incomplete_outputs':error.incomplete_outputs} if isinstance(error,IncompleteOutputError) else {})}
        print(json.dumps(payload,ensure_ascii=False));return 1

if __name__=='__main__':raise SystemExit(main())
