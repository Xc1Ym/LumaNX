from __future__ import annotations
import json, os, re, shutil, subprocess, tempfile, time, uuid, zipfile
from pathlib import Path
from core import *
import managed_sources
import mario_kart_world as mkw

def setup(c):
    c.begin('创建游戏库',1,1)
    if not c.library.is_dir(): c.library.mkdir(parents=True)
    mark = c.library / '.nsmac-library.json'; info = read(mark)
    if info is None:
        if any(p.name != '.DS_Store' for p in c.library.iterdir()): raise Failure('请选择空文件夹或已有 LumaNX 游戏库，避免混入其他文件。')
        info = {'schema':1,'id':uuid.uuid4().hex}; atomic(mark,info)
    for name in ['sources','games','cache','saves','temp','mappings']: (c.library/name).mkdir(exist_ok=True)
    if not (c.library/'catalog.json').exists(): c.save_catalog({'schema':1,'games':[]})
    return {'library':str(c.library),'libraryId':info['id']}

def preflight(c):
    c.begin('检查系统与工具链',1,1)
    from toolchain import inspect_environment, supports_removal
    checks = inspect_environment(c)
    from engine import inspect_source
    try: engine_info=inspect_source(c)
    except Failure: engine_info=None
    return {'engineInfo':engine_info,'checks':checks,'ready':all(x['ok'] for x in checks if 'prepare' in x['requiredFor']),
            'launchReady':all(x['ok'] for x in checks if 'launch' in x['requiredFor']),
            'canUninstallMetal':supports_removal(c)}

def keys(c):
    c.begin('导入玩家密钥',1,1); src=Path(c.r['path']); count=validate_keys(src)
    c.keys.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    # Validate the candidate against an existing managed NSP before replacing a working key.
    candidate=c.keys.with_suffix('.candidate'); candidate.write_bytes(src.read_bytes()); os.chmod(candidate,0o600)
    verified=False
    try:
        packages=[p for g in c.catalog()['games'] for p in g['packages'] if p.get('sourceKind') not in ('dump','nup')]
        if packages:
            inspect(c,managed_sources.resolve(c,packages[0]),candidate); verified=True
        os.replace(candidate,c.keys); os.chmod(c.keys,0o600)
    finally:
        candidate.unlink(missing_ok=True)
    atomic(c.private/'keys/status.json',{'entries':count,'verified':verified,'imported':time.time()})
    return {'entries':count,'verified':verified,'message':'已验证解密能力' if verified else '格式检查通过；首次读取 NSP 时验证解密能力'}

def inspect(c,path,key=None,icon=None):
    lines=[]
    reader=c.nx()
    try: c.run([reader,key or c.keys,'--inspect',path]+([icon] if icon else []),on_line=lines.append)
    except Failure: raise Failure('无法解密或验证游戏元数据，请检查密钥、文件完整性及引擎格式支持。')
    try: return json.loads(next(l for l in reversed(lines) if l.startswith('{')))
    except (StopIteration,ValueError): raise Failure('无法识别游戏元数据，请检查密钥、文件完整性和文件类型。')

def requirements(g,p,derived_profiles=False):
    if not p: return ['此游戏尚无原生适配配置']
    if g.get('sourceKind') in ('dump','nup'): derived_profiles=False
    if derived_profiles and any(x['type']=='base' and x['version']==0 for x in g['packages']): return []
    packages=g['packages']; need=([] if g.get('sourceKind')=='nup' else ['v0'])+list(dict.fromkeys([p['package']]+p.get('shader_versions',p['package']).split()))
    if mkw.update_selected(g):
        if p['builds'].get(mkw.INTERNAL, {}).get('main') != mkw.MAIN:
            return ['当前引擎缺少 Mario Kart World 1.8.0 配置。']
        need=[mkw.INTERNAL]
    have={f"v{x['version']}" for x in packages if x['type'] in ('base','update')}
    missing=['缺少本体 v0' if v=='v0' else f'缺少更新 {v}（{p["builds"].get(v,{}).get("display","配置指定版本")}）' for v in need if v not in have]
    for x in packages:
        ver=f"v{x['version']}"
        if x['type'] in ('base','update') and ver in need and ver in p['builds']:
            for mod,bid in p['builds'][ver].items():
                if mod!='display' and x.get('builds',{}).get(mod)!=bid: missing.append(f'{ver} 的 {mod} 构建标识与已适配版本不同')
    return missing

def scan_sources(c):
    import conversion, dump
    files=[];dumps=[];c.begin('扫描游戏文件',1,1)
    for s in c.r['paths']:
        p=Path(s).expanduser()
        if p.is_symlink(): raise Failure('不接受指向游戏库之外的符号链接。')
        p=p.resolve()
        if p.is_dir():
            for parent,dirs,names in os.walk(p,followlinks=False):
                c.check();folder=Path(parent)
                dirs[:]=sorted(d for d in dirs if not (folder/d).is_symlink())
                if dump.is_dump(folder): dumps.append(folder);dirs[:]=[];continue
                files.extend(folder/n for n in sorted(names) if Path(n).suffix.lower()[1:] in conversion.FORMATS|{'nup'} and (folder/n).is_file() and not (folder/n).is_symlink())
        elif p.is_file() and p.suffix.lower()[1:] in conversion.FORMATS|{'nup'}: files.append(p)
        else: raise Failure('请选择 NSP、XCI、NSZ、XCZ、NUP 文件或已解包游戏目录。')
    files=list(dict.fromkeys(files))
    if not files and not dumps: raise Failure('所选位置没有支持的游戏文件。')
    return files,list(dict.fromkeys(dumps))


def scan_import(c):
    """Inspect source metadata without copying or registering game content."""
    import dump, nup
    files, dumps = scan_sources(c)
    entries = []
    for path in [*files, *dumps]:
        c.check()
        folder = path in dumps
        fmt = 'Dump' if folder else path.suffix[1:].upper()
        entry = dict(path=str(path), name=path.name, format=fmt,
                     requiresKeys=fmt not in ('NUP', 'Dump'), packages=[])
        entries.append(entry)
        try:
            if not folder:
                entry['size'] = path.stat().st_size
            if fmt == 'NUP':
                with nup.opened(c, path) as (parser, container):
                    _, profile, packages = nup.metadata(c, parser, container)
                    entry['allowsPackageSelection'] = not container.siblings and len(packages) > 1
                    if entry['allowsPackageSelection']:
                        from nup_subset import size_groups, subset_size
                        _, base, updates, dlc = parser.scan(container)
                        by_type = {'update': updates, 'dlc': dlc}
                        choices = {}
                        for package in packages:
                            kind = package['type']
                            identifier = int(package['titleId'], 16) if kind == 'dlc' else package['version']
                            choices[nup.package_key(package)] = base if kind == 'base' else by_type[kind][identifier]
                        groups = size_groups(c, parser, container, choices)
                        header, toc_header = parser.SUPER.size, parser.TOC.size
                        entry['subsetSizing'] = dict(groups=groups, headerBytes=header, tocHeaderBytes=toc_header)
                        for package in packages:
                            package['standaloneBytes'] = subset_size(groups, {nup.package_key(package)}, header, toc_header)
                    candidates = (k for k in container.packages if k.kind in (parser.BASE, parser.UPDATE) and k.exefs != parser.NO_DIR)
                    selected = max(candidates, key=lambda k: k.version)
                    name, display, _ = nup.control_data(c, parser, container, selected)
                    if display:
                        newest = max((p for p in packages if p['type'] != 'dlc'), key=lambda p: p['version'])
                        newest['display'] = display
                entry['title'] = name or profile['name']
                entry['requirements'] = requirements(dict(id=profile['id'], sourceKind='nup', packages=packages), profile)
            elif folder:
                _, profile, packages = dump.scan(c, path)
                entry['title'] = profile['name']
                entry['requirements'] = requirements(dict(sourceKind='dump', packages=packages), profile)
            elif fmt in ('NSZ', 'XCZ') or not c.keys.is_file():
                entry['metadataDeferred'] = True
                continue
            else:
                packages = container_packages(inspect(c, path))
            entry['packages'] = [
                {key: package.get(key) for key in ('type', 'version', 'display', 'titleId', 'name', 'standaloneBytes')}
                for package in packages
            ]
        except (Failure, OSError) as error:
            entry['error'] = str(error)
    return {'requiresKeys': any(e['requiresKeys'] for e in entries), 'containers': len(files),
            'dumps': len(dumps), 'entries': entries}


def import_games(c):
    import conversion, dump, nup
    files,dumps=scan_sources(c)
    nups=[p for p in files if p.suffix.lower()=='.nup']
    files=[p for p in files if p.suffix.lower()!='.nup']
    if files:
        if not c.keys.exists(): raise Failure('请先导入玩家自己的 prod.keys。')
        validate_keys(c.keys)
    results=[dump.import_game(c,folder) for folder in dumps]
    results.extend(nup.import_game(c,path) for path in nups)
    if files:
        with conversion.import_packages(c,files) as packages:
            results.extend(import_containers(c,packages)['imports'])
    return {'imports':results}


def container_packages(info):
    # Legacy reader responses remain readable; all new snapshots emit schema 2.
    if not isinstance(info,dict): raise Failure('无法识别游戏元数据，请检查密钥、文件完整性和文件类型。')
    packages=info.get('packages') if info.get('schema')==2 else [info]
    if not isinstance(packages,list) or not packages: raise Failure('无法识别游戏元数据，请检查密钥、文件完整性和文件类型。')
    identities=set()
    for package in packages:
        if not isinstance(package,dict) or any(not isinstance(package.get(k),str) or not re.fullmatch('[0-9A-F]{16}',package[k]) for k in ('titleId','baseId')):
            raise Failure('无效的游戏标识。')
        if package.get('type') not in ('base','update','dlc') or type(package.get('version')) is not int or not 0<=package['version']<=0xffffffff:
            raise Failure('无法识别游戏元数据，请检查密钥、文件完整性和文件类型。')
        identity=(package['titleId'],package['version'],package['type'])
        if identity in identities: raise Failure('无法识别游戏元数据，请检查密钥、文件完整性和文件类型。')
        identities.add(identity)
    return packages


def import_containers(c, files, *, unhide=True, expected_hashes=None):
    from derived import supported
    dynamic=supported(c.engine)
    ps=profiles(c.engine); results=[]
    for i,src in enumerate(files):
        c.begin(f'读取游戏元数据（{i+1}/{len(files)}）',i*5+1,len(files)*5)
        with tempfile.TemporaryDirectory(prefix='metadata-',dir=c.private) as directory:
            icons=Path(directory); info=inspect(c,src,icon=icons); packages=container_packages(info)
            metadata_schema=2 if info.get('schema')==2 else 1
            c.begin('正在校验源文件内容',i*5+2,len(files)*5); sha=digest(src,c.progress)
            if expected_hashes is not None and expected_hashes[str(src)]!=sha:
                raise Failure('托管源文件已丢失或内容发生改变，请重新导入。')
            with c.lock():
                cat=c.catalog()
                if any(g.get('sourceKind') in ('dump','nup') and g['packages'] and any(p['baseId']==g['id'] for p in packages) for g in cat['games']):
                    raise Failure('同一游戏不能混用游戏包和解包目录，请先清理托管源文件。')
                previous=[p for g in cat['games'] for p in g['packages'] if p['sha256']==sha]
                old_ids={(p['titleId'],p['version'],p['type']) for p in previous}
                new_ids={(p['titleId'],p['version'],p['type']) for p in packages}
                duplicate=bool(previous) and old_ids==new_ids
                # A merged container is copied once; every logical package points at it.
                first=packages[0]
                dest=managed_sources.local_path(c,previous[0]) if previous else c.library/'sources'/first['baseId']/f'{first["titleId"]}_v{first["version"]}_{sha[:12]}{src.suffix.lower()}'
                nas_location=None
                for old in previous:
                    if not old.get('nasSource'): continue
                    try:
                        registered=managed_sources.resolve(c,old)
                        if registered != src.resolve():
                            managed_sources.verify(c,old,registered,c.progress)
                        nas_location=old['nasSource']
                        dest=managed_sources.local_path(c,old)
                        break
                    except (Failure,OSError):
                        continue
                if nas_location is None and (not dest.is_file() or dest.resolve()!=src.resolve()):
                    free=shutil.disk_usage(c.library).free
                    reserve=512*2**20 if src.stat().st_dev==c.library.stat().st_dev else src.stat().st_size+512*2**20
                    if free<reserve: raise Failure('游戏库可用空间不足，复制尚未开始。')
                    tmp=dest.with_suffix('.partial'); tmp.parent.mkdir(parents=True,exist_ok=True); tmp.unlink(missing_ok=True)
                    try:
                        c.begin('复制游戏文件到游戏库',i*5+3,len(files)*5);clone(src,tmp,c.progress)
                        c.begin('校验托管副本',i*5+4,len(files)*5)
                        if digest(tmp,c.progress)!=sha: raise Failure('复制后校验失败，原始文件未改动。')
                        c.check(); os.replace(tmp,dest)
                    finally: tmp.unlink(missing_ok=True)
                c.begin('登记游戏内容',i*5+5,len(files)*5)
                for g in cat['games']:
                    g['packages']=[p for p in g['packages'] if p['sha256']!=sha]
                for package in sorted(packages,key=lambda p:p['version']):
                    tid=package['baseId']; g=next((g for g in cat['games'] if g['id']==tid),None)
                    if g is None:
                        g={'id':tid,'name':package.get('name') or ps.get(tid,{}).get('name',tid),'display':'','packages':[],'hidden':False}; cat['games'].append(g)
                    if unhide: g['hidden']=False
                    g.pop('sourceKind',None)
                    record=package|{'path':str(dest.relative_to(c.library)),'size':src.stat().st_size,'sha256':sha,'metadataSchema':metadata_schema}
                    if nas_location: record['nasSource']=nas_location
                    g['packages'].append(record)
                    if package.get('name'): g['name']=package['name']
                    selected=max((p for p in g['packages'] if p['type'] in ('base','update')),key=lambda p:p['version'],default={})
                    g['display']=selected.get('display','')
                    icon=c.library/'games'/tid/'cover.jpg'; candidate=icons/(package['titleId']+'.jpg')
                    if candidate.is_file():
                        icon.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(candidate,icon)
                    g['compatibility']=ps.get(tid,{}).get('compatibility','unsupported'); g['missing']=requirements(g,ps.get(tid),dynamic); g['cover']=str(icon.relative_to(c.library)) if icon.exists() else ''
                c.save_catalog(cat)
                for tid in dict.fromkeys(p['baseId'] for p in packages): results.append({'name':src.name,'duplicate':duplicate,'id':tid})
    atomic(c.private/'keys/status.json',read(c.private/'keys/status.json',{})|{'verified':True})
    return {'imports':results}


def refresh_container_metadata(c):
    # Upgrade already imported merged files once the new private reader is ready.
    cat=c.catalog()
    pending={p['path']:p for g in cat['games'] for p in g['packages'] if p.get('metadataSchema',0)<2 and not g.get('hidden')}
    if not pending or not c.keys.is_file(): return
    try: c.nx()
    except Failure: return
    for path in sorted(pending):
        try:
            package=pending[path]
            source=managed_sources.resolve(c,package)
            if source.is_file(): import_containers(c,[source],unhide=False,expected_hashes={str(source):package['sha256']})
        except (Failure,OSError):
            # Keep the last successful catalogue when a disk/key is unavailable.
            continue


def key_status(c):
    if not c.keys.is_file():
        return {'ready':False,'verified':False,'message':'尚未导入 prod.keys'}
    try:
        count=validate_keys(c.keys)
    except (Failure,OSError,UnicodeError):
        return {'ready':False,'verified':False,'message':'密钥文件不可用，请重新导入 prod.keys'}
    status=read(c.private/'keys/status.json',{})
    verified=status.get('verified') is True
    return {'ready':True,'entries':count,'verified':verified,'message':'已验证解密能力' if verified else '格式通过，首次导入游戏时验证解密能力'}

def online_preparation(game, profile, dynamic):
    from derived import plan
    issues = requirements(game, profile, dynamic)
    if not game['packages']:
        issues = ['添加 Nextendo 支持前，请先导入此游戏的源文件。']
    if not profile:
        return {'issues':issues}
    strategy = plan(game, profile, dynamic)
    # The derived profile reads the merged game's control metadata during extraction.
    version = (mkw.RETAIL if mkw.update_selected(game) else
               profile['builds'].get(strategy['version'], {}).get('display') if strategy['mode'] == 'registered' else None)
    from online import unpatched
    patch_free = (mkw.update_selected(game) or (game['id'] != mkw.TITLE and unpatched(game['id'], version))) and not issues
    result = {'version':version, 'issues':issues}
    if patch_free: result['patchFree']=True
    return result


def catalog(c):
    from engine import inspect_source
    try: selected_engine = inspect_source(c)
    except Failure: selected_engine = None
    if selected_engine: refresh_container_metadata(c)
    c.begin('读取游戏库',1,1); cat=c.catalog(); ps=profiles(c.engine) if selected_engine else {}
    from incremental import pipeline_version
    from derived import plan, supported
    from online import select_engine, offline_runtime as online_runtime, engine_version, newer_engine
    try:
        online_engine = select_engine(c.r)
        online_profiles = profiles(online_engine)
        online_dynamic = supported(online_engine)
        online_engine_issue = None
    except (Failure, OSError, ValueError, IndexError) as error:
        online_engine = None
        online_profiles, online_dynamic = {}, False
        online_engine_issue = str(error) if isinstance(error, Failure) else '所选联机引擎不可用，请在设置中重新选择。'
    pipeline=pipeline_version()
    for g in cat['games']:
        g['buildMissing']=requirements(g,ps.get(g['id']),bool(selected_engine and selected_engine.get('derivedProfiles')))
        g['missing']=list(g['buildMissing']); g['compatibility']=ps.get(g['id'],{}).get('compatibility','unsupported')
        p=ps.get(g['id'])
        strategy=plan(g,p,bool(selected_engine and selected_engine.get('derivedProfiles'))) if p else {}
        g['preparationMode']=strategy.get('mode','registered')
        g['preparationVersion']=strategy.get('version','')
        selected=next((x for x in g['packages'] if p and f"v{x['version']}"==strategy.get('version',p.get('package')) and x['type'] in ('base','update')),None)
        if selected: g['display']=selected['display'] or p['builds'].get(strategy.get('version',p['package']),{}).get('display',strategy.get('version',''))
        nas_online=g.get('nasRuntime',{}).get('slot')=='nextendo-shared'
        g['onlineReady']=nas_online or any((c.library/'games'/g['id']/name/'current/online/routes.tsv').is_file() for name in ('nextendo','nextendo-shared'))
        # The engine an online build was made with, and whether the selected engine is newer.
        if g['onlineReady']:
            built=next((read(c.library/'games'/g['id']/name/'current/manifest.json',{}).get('nextendoEngineVersion')
                        for name in ('nextendo-shared','nextendo') if (c.library/'games'/g['id']/name/'current/manifest.json').is_file()),None)
            if built is None and nas_online: built=g.get('nasRuntime',{}).get('nextendoEngineVersion')
            if built: g['onlineEngineVersion']=built
            current=engine_version(online_engine) if online_engine else None
            if current and newer_engine(current,built): g['nextendoEngineUpdate']=current
        g['sourcesOnNAS']=any(p.get('nasSource') for p in g['packages'])
        g['localManagedSourceSize']=sum({p['path']:p.get('size',0) for p in g['packages'] if not p.get('nasSource')}.values())
        g['onlinePreparation'] = (online_preparation(g, online_profiles.get(g['id']), online_dynamic)
                                  if online_engine_issue is None else {'issues':[online_engine_issue]})
        manifest=read(c.library/'games'/g['id']/'current/manifest.json',{})
        cover=c.library/'games'/g['id']/'cover.jpg'; g['cover']=str(cover) if cover.exists() else ''
        # Without a local offline build, the online build also plays offline (see build.launch).
        shared=None if manifest else online_runtime(c,g['id'])
        shared_manifest=read(shared/'manifest.json',{}) if shared else {}
        nas_runtime=g.get('nasRuntime',{}) if not (manifest or shared_manifest) else {}
        g['offlineFromOnline']=bool(shared_manifest) or (bool(nas_runtime) and nas_online)
        g['playingFromNAS']=bool(nas_runtime)
        # Version and capability fields describe what an offline launch runs; only a
        # local offline build can need preparing again, so `manifest` stays offline-only.
        offline_manifest=manifest; manifest=manifest or shared_manifest
        g['ready']=bool(manifest or nas_runtime)
        g['assetCompression']=bool((manifest or nas_runtime).get('assetCompression'))
        g['assetCompressionCapable']=manifest.get('assetCompressionReader')==1
        g['assetCompressionRequested']=bool(g.get('assetCompressionRequested',False))
        archive=g.get('runtimeArchive',{})
        g['archived']=bool(archive.get('path')) and not g['ready']
        g['archivePath']=archive.get('path')
        g['archiveSize']=archive.get('size')
        g['restoreSize']=archive.get('runtimeSize')
        if g['ready'] or g['archived']: g['missing']=[]
        g['runtimeVersion']=manifest.get('version','') or nas_runtime.get('version','') or archive.get('version','')
        runtime_metadata = manifest or nas_runtime or archive
        g['runtimeInternalVersion'] = runtime_metadata.get('internalVersion')
        g['runtimeRetailVersion'] = runtime_metadata.get('retailVersion')
        g['runtimeRetailVersionSource'] = runtime_metadata.get('retailVersionSource')
        g['inputConfig']=(manifest or nas_runtime).get('inputConfig',True) if manifest or nas_runtime else bool(selected_engine and selected_engine['inputConfig'])
        manifest=offline_manifest
        g['needsPreparation']=bool(manifest) and (selected_engine is not None and manifest.get('engine') != selected_engine['fingerprint'] or bool(g['packages']) and manifest.get('sourceHashes') != sorted(x['sha256'] for x in g['packages']))
        if manifest and manifest.get('pipeline')!=pipeline: g['needsPreparation']=True
    cat['profiles']=[{'id':x['id'],'name':x['name'],'compatibility':x['compatibility'],'version':x['builds'].get(x['package'],{}).get('display','')} for x in ps.values()]
    cat['jobs']=[read(p) for p in (c.private/'jobs').glob('*.json') if p!=c.jobpath]
    cat['keys']=key_status(c)
    return cat

def remove(c):
    c.begin('移出游戏库',1,1)
    with c.lock():
        cat=c.catalog(); g=next(g for g in cat['games'] if g['id']==c.r['gameId'])
        g['hidden']=True; c.save_catalog(cat)
    return {}

def clean(c):
    with c.lock('execution'), c.lock():
        g=c.game(); kind=c.r['kind']
        if kind=='sources':
            c.begin('删除托管源文件',1,1)
            cat=c.catalog()
            game=next(x for x in cat['games'] if x['id']==g['id'])
            if (c.library/'sources').is_symlink(): raise Failure('托管源文件路径无效，未执行清理。')
            sources=contained(c.library,c.library/'sources')
            def source_path(package):
                return contained(sources,c.library/package['path'])
            candidates={source_path(p) for p in game['packages'] if not p.get('nasSource')}
            if game.get('sourceKind')=='dump':
                # Re-importing a changed tree can leave an unreferenced revision.
                # Explicit source cleanup also removes those managed revisions.
                parent=contained(sources,sources/g['id'])
                candidates.update(contained(sources,p) for p in parent.glob('*.dump')
                    if re.fullmatch(r'[0-9A-F]{16}_v[0-9]+_[0-9a-f]{64}\.dump',p.name))
            if game.get('sourceKind')=='nup':
                parent=contained(sources,sources/g['id'])
                candidates.update(contained(sources,p) for p in parent.glob('*.nup')
                    if re.fullmatch(re.escape(g['id'])+r'_[0-9a-f]{64}\.nup',p.name))
            # Hidden games still own their files. A container may live under another title.
            shared={source_path(p) for other in cat['games'] for p in other['packages']
                    if other['id']!=g['id'] or p.get('nasSource')}
            paths=sorted(candidates-shared)
            if any(p.is_dir() and not (p.suffix=='.dump' and all(x.get('sourceKind')=='dump' for x in game['packages'] if source_path(x)==p)) for p in paths):
                raise Failure('托管源文件路径无效，未执行清理。')
            c.check()
            # Detach references first: cancellation can leave orphans, never dangling
            # references belonging to another game or a partially deleted catalogue.
            game['packages']=[p for p in game['packages'] if p.get('nasSource')]
            c.save_catalog(cat)
            for index,path in enumerate(paths,1):
                c.check()
                if path.is_dir():
                    for entry in sorted(path.rglob('*'),key=lambda p:len(p.parts),reverse=True):
                        c.check()
                        if entry.is_symlink() or entry.is_file(): entry.unlink()
                        else: entry.rmdir()
                    path.rmdir()
                else: path.unlink(missing_ok=True)
                c.emit(done=index,total=len(paths),unit='files')
            return {'retainedShared':len(candidates & shared)}
        if kind=='cache':
            cache=c.library/'cache';path=cache/g['id']
            if cache.is_symlink() or path.is_symlink(): raise Failure('托管源文件路径无效，未执行清理。')
            paths=[contained(cache,path)]
        else: raise Failure('无效的清理范围。')
        c.begin('清理构建缓存' if kind=='cache' else '删除托管源文件',1,1)
        for p in paths:
            if p.exists():
                p=contained(c.library,p)
                entries=sorted(p.rglob('*'),key=lambda path:len(path.parts),reverse=True)+[p]
                for index,path in enumerate(entries,1):
                    c.check()
                    if path.is_symlink() or path.is_file():path.unlink()
                    else:path.rmdir()
                    c.emit(done=index,total=len(entries),unit='files')
    return {}

def diagnostics(c):
    from diagnostics import redact
    c.begin('收集诊断日志',1,2)
    out=Path(c.r['path'])
    candidates=[]
    for base in (c.private/'logs',c.library/'cache'):
        if base.exists():
            for path in base.rglob('*.log'):
                c.check()
                if not path.is_symlink() and path.resolve().is_relative_to(base.resolve()) and path.stat().st_size<=8*2**20:candidates.append(path)
    c.begin('导出诊断',2,2)
    temporary=out.with_name('.'+out.name+'.'+uuid.uuid4().hex+'.partial')
    # Allowlist only status records and text logs; never requests, sources, keys, saves, or cache.
    try:
        with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('system.json',json.dumps({'schema':1,'engine':'external','jobs':[{k:redact(v,c) if isinstance(v,str) else v for k,v in read(p,{}).items() if k in ('id','state','operation','stage','message')} for p in (c.private/'jobs').glob('*.json')]}))
            for index,p in enumerate(candidates,1):
                c.check();text=redact(p.read_text(errors='replace'),c,limit=None)
                z.writestr('logs/'+hashlib.sha256(str(p).encode()).hexdigest()[:12]+'.log',text)
                c.emit(done=index,total=len(candidates),unit='files')
        c.check();os.replace(temporary,out)
    finally:temporary.unlink(missing_ok=True)
    return {'path':str(out)}
