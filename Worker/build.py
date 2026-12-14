"""Build macOS runtime files directly using supported game profiles."""
from __future__ import annotations
import contextlib, importlib.util, json, os, re, shutil, subprocess, sys, time
from pathlib import Path
from inspect import signature
from core import *
from library import requirements, inspect
import milestones as ms
import managed_sources
from shader_artifacts import generate_tables, validate_library

class ShaderProgress:
    """Count only finished reflection/library pairs; do not infer progress from queue order."""
    def __init__(self,g,repo,cache,progress=None):
        self.keys=set()
        for line in g.table('shader_map.tsv').read_text().splitlines():
            columns=line.split('\t')
            if len(columns)>4 and (columns[0].endswith('.bin') or columns[0].startswith('main.rodata@')):self.keys.add(columns[3])
        chain=chain_of(repo,g)
        self.path=Path(cache)/('b-'+chain)
        self.progress=Path(progress) if progress else None
        self.latest=None
    def __call__(self):
        if self.progress:
            try:
                value=json.loads(self.progress.read_text())
                done,total=value['done'],value['total']
                if not isinstance(done,(int,float)) or not isinstance(total,(int,float)) or not 0<=done<=total or total<=0: raise ValueError('invalid progress')
                self.latest=value
            except (OSError,ValueError,KeyError,TypeError): pass
            value=self.latest
            if value:
                done,total=value['done'],value['total']
                if value.get('step')=='cache check':
                    return dict(done=done,total=total,unit='shaders',step='Checking shader cache')
                if done<total:
                    return dict(done=done,total=total,unit='shaders',step='Compiling shaders')
                image=Path(str(self.path)+'.img.part')
                try: size=image.stat().st_size
                except OSError: size=None
                if size is not None:
                    return dict(done=size,total=None,unit='B',step=f'All {int(total):,} shaders compiled; packaging library')
                return dict(done=None,total=None,unit='shaders',step=f'All {int(total):,} shaders compiled; finalizing shader tables')
            return dict(done=None,total=None,unit='shaders',step='Preparing shader compiler')
        names=set(os.listdir(self.path)) if self.path.is_dir() else set()
        done=sum(k+'_b.json' in names and k+'_b.metallib' in names for k in self.keys)
        return {'done':done,'total':len(self.keys),'unit':'shaders','step':'编译并验证 Metal 库'}

class Stages:
    def __init__(self,c,root,graph=None,legacy=None):
        from incremental import cache_object, checkpoints
        __import__('compact_cache').restore(c, root)
        self.c=c; self.root=root; self.file=root/'checkpoints.json'; self.saved=checkpoints(self.file)
        self.warningfile=root/'checkpoint-warnings.json';self.warnings=cache_object(self.warningfile)
        self.graph=graph;self.legacy=legacy or {}
        self.inputfile=root/'stage-inputs.json';self.inputs={k:v for k,v in cache_object(self.inputfile).items() if isinstance(v,dict)}
        self.rebuilt=[]
    def layout(self,paths,name=''):
        from incremental import excluded
        files=[];directories=[]
        for path in paths:
            path=Path(path)
            contained(self.root,path)
            if not path.exists(): return None
            entries=[path]+(sorted(path.rglob('*')) if path.is_dir() else [])
            for p in entries:
                self.c.check();rel=str(p.relative_to(self.root))
                if excluded(name,rel): continue
                if p.is_symlink(): return None
                if p.is_dir(): directories.append(rel)
                elif p.is_file(): files.append(p)
                else: return None
        return files,sorted(directories)
    def snapshot(self,paths,name=''):
        out={};files=[]
        layout=self.layout(paths,name)
        if layout is None: raise Failure('阶段没有生成完整产物，未记录成功缓存。')
        files=layout[0]
        total=sum(p.stat().st_size for p in files);done=0
        self.c.emit('message','验证阶段产物')
        for p in files:
            self.c.check();size=p.stat().st_size
            out[str(p.relative_to(self.root))]=[size,digest(p,lambda n,t:self.c.progress(done+n,total))];done+=size
        if not out: raise Failure('阶段没有生成完整产物，未记录成功缓存。')
        return out
    def run(self,name,paths,fn,milestone=None,*,optional_paths=()):
        def outputs():
            return [*paths, *(p for p in optional_paths if p.exists() or p.is_symlink())]
        if milestone: ms.enter(self.c,milestone,name)
        else: self.c.begin(name)
        old=self.saved.get(name)
        wanted=self.graph.key(name,self.saved) if self.graph else None
        prior=self.inputs.get(name,{})
        if self.graph and wanted!=(prior.get('key') or self.legacy.get(name)): old=None
        valid=bool(old);done=0;total=sum(v[0] for v in old.values()) if old else 0
        layout=self.layout(outputs(),name) if valid else None
        if valid and (layout is None or {str(p.relative_to(self.root)) for p in layout[0]}!=set(old)
                or prior.get('directories',layout[1])!=layout[1]): valid=False
        if valid:
            for p,v in old.items():
                self.c.check();path=self.root/p
                if not path.is_file() or path.stat().st_size!=v[0] or digest(path,lambda n,t:self.c.progress(done+n,total))!=v[1]:valid=False;break
                done+=v[0]
        if valid:
            if self.graph:
                self.inputs[name]=dict(key=wanted,directories=layout[1]);atomic(self.inputfile,self.inputs)
            ms.cached(self.c)
            for warning in self.warnings.get(name,[]): self.c.report(warning)
            self.c.emit('cache','已验证并复用完成阶段',done=1,total=1); return
        # Invalidate the checkpoint before deleting or invoking a producer. A
        # failed or cancelled rebuild can never promote partially written files.
        self.saved.pop(name,None);self.inputs.pop(name,None)
        atomic(self.file,self.saved);atomic(self.inputfile,self.inputs)
        for p in outputs():
            if Path(p).is_symlink(): Path(p).unlink()
            elif Path(p).is_dir(): shutil.rmtree(p)
            elif Path(p).exists(): Path(p).unlink()
        fn(); self.c.check(); self.saved[name]=self.snapshot(outputs(),name)
        if self.graph: self.inputs[name]=dict(key=wanted,directories=self.layout(outputs(),name)[1])
        self.warnings[name]=[d for d in self.c.job.get('diagnostics',[]) if d.get('stage')==name and d['severity']=='warning']
        atomic(self.warningfile,self.warnings);atomic(self.file,self.saved);atomic(self.inputfile,self.inputs)
        self.rebuilt.append(name)
        self.c.emit('stageComplete','阶段完成',done=1,total=1)

def tools(c,target='macos'):
    from toolchain import require_environment
    require_environment(c)
    env=c.env(); result={}
    for key,args in [('clang',['xcrun','clang','--version']),('metal',['xcrun','-sdk','macosx','metal','--version'])]:
        p=subprocess.run(args,env=env,capture_output=True,text=True)
        if p.returncode or (key=='metal' and 'Apple metal version' not in p.stdout): raise Failure('Apple 工具链不完整，请在设置中安装 Xcode 和 Metal 编译组件。')
        result[key]=p.stdout.strip()
    sc=shutil.which('spirv-cross',path=env['PATH'])
    if not sc: raise Failure('着色器转换组件缺失，请重新安装完整应用。')
    result['spirv-cross']=digest(sc)
    result['runtime']=digest(c.runtime/'versions.json')
    result['macos-sdk']=subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-version'],env=env,text=True).strip()
    result['macos-sdk-build']=subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-build-version'],env=env,text=True).strip()
    from engine import inspect_source, prepared_tools
    info = inspect_source(c)
    prepared = prepared_tools(c,info)
    result['engineSource'] = info['fingerprint']; result['engine'] = info['fingerprint']
    result['inputConfig'] = info['inputConfig']
    reader_bin = prepared/'tools/nx_extract/nx_extract'
    reader_dll = prepared/'tools/nx_extract/nx_extract.dll'
    lib_dll = prepared/'tools/nx_extract/LibHac.dll'
    result['reader'] = digest(reader_dll if reader_dll.is_file() else reader_bin)
    result['readerLibrary'] = digest(lib_dll if lib_dll.is_file() else reader_bin)
    result['readerSDK'] = read(prepared/'ready.json',{}).get('sdk','')
    if target == 'ios':
        from ipa import environment
        result['ios'] = environment(c)[1]
    return result


def refresh_engine(c,root,tc):
    """Rebuild the private engine copy; the marker ties it to the current source fingerprint."""
    repo=root/'engine'; tmp=root/'engine.partial'; shutil.rmtree(tmp,ignore_errors=True)
    from engine import prepared_tools
    shutil.copytree(prepared_tools(c)/'source',tmp,ignore=shutil.ignore_patterns('bin','obj','gen','__pycache__','.git','dmhost'))
    (tmp/'.source-ready').write_text(tc['engineSource'])
    if repo.exists(): shutil.rmtree(repo)
    tmp.rename(repo)

def chain_tools(c,repo,env,root):
    # Tool changes produce a new private lock, chain, shader output, c1 table and host together.
    lock_tool=repo/'dm/gfx/tools/tool_lock.py'
    if not lock_tool.is_file(): lock_tool=repo/'dm/gfx/tools/dmsh_chain.py'
    c.run([sys.executable,lock_tool,'--update-lock'],root/'logs/toolchain.log',env)
    c.run([sys.executable,repo/'dm/gfx/tools/dmsh_chain.py','--header'],root/'logs/toolchain.log',env)
    c.run([sys.executable,lock_tool,'--check-tools'],root/'logs/toolchain.log',env)
    lock=repo/'dm/gfx/tools/dmsh_chain.lock'
    if not lock.is_file() or 'missing' in lock.read_text(): raise Failure('Metal 工具链不可用，无法创建一致的着色器链。')

def ensure_chain_header(c,root,repo,env,tc,gp=None):
    """A hand-patched or damaged engine copy can exit cleanly without writing the header (issue #9)."""
    if chain_of(repo,gp): return
    refresh_engine(c,root,tc); chain_tools(c,repo,env,root)
    if not chain_of(repo,gp): raise Failure('着色器链头文件仍未生成，请查看 toolchain.log；若 nxnative 与当前版本不兼容，请更新后删除该游戏缓存重试。')


def container_runner(c, g):
    def run(args, *positional, **keywords):
        if Path(args[0]).name == 'nx_extract' and Path(args[0]) == c.nx() and len(args)>=5 and str(args[2]) != '--inspect':
            # The launcher installs, validates and exports directory-based RomFS.
            # New upstream stages request images; use the reader's supported
            # folder mode until the complete launcher pipeline supports images.
            if '--romfs-image' in args:
                args=[a for a in args if a != '--romfs-image']
                if str(args[2]) == '--aoc':
                    args[4]=Path(args[4]).with_suffix('')
            if str(args[2]) == '--aoc':
                index=int(Path(args[4]).name)
                title=int(g.get('titleId',g['id']),16)+0x1000+index
                package=max((p for p in g['packages'] if p['type']=='dlc' and int(p['titleId'],16)==title),key=lambda p:p['version'])
                version=package['version']
            else:
                title=int(g.get('titleId',g['id']),16)
                match=re.fullmatch(r'v([0-9]+)(?:\.partial)?',Path(args[4]).name)
                if not match: raise Failure('无法识别游戏元数据，请检查密钥、文件完整性和文件类型。')
                version=int(match[1])
            args=[*args,f'--lumanx-title={title:016X}',f'--lumanx-version={version}']
        return c.run(args,*positional,**keywords)
    return run


def prepare(c,g,target='macos'):
    if g.get('sourceKind') in ('dump','nup') and target!='macos':
        raise Failure('NUP 与已解包游戏目前仅支持 Mac 运行，尚未开放 IPA 导出。')
    from engine import inspect_source
    info=inspect_source(c)
    dynamic=info.get('derivedProfiles',False) and getattr(c,'r',{}).get('operation')!='migrate'
    title_id=g.get('titleId',g['id'])
    from derived import supported
    from library import preparation_strategy
    if g.get('independentSource'):
        dynamic = supported(c.engine)
    ps=profiles(c.engine); profile=ps.get(title_id); missing=requirements(g,profile,dynamic)
    if missing: raise Failure('；'.join(missing))
    strategy=preparation_strategy(g,profile,dynamic)
    from incremental import Graph, engine_matches, legacy_keys, pipeline_version, workspace
    tc=tools(c,target); identity={'tools':tc,'sources':sorted(x['sha256'] for x in g['packages']),'game':g['id'],'target':target,'schema':3,'preparation':strategy,'pipeline':pipeline_version(target)}
    key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:24]
    root=workspace(c,g,target,key)
    c.legacyStageInputs=legacy_keys(c,root,g,target)
    repo=root/'engine'
    from engine import prepared_tools
    source=prepared_tools(c)/'source'
    if not (repo/'.source-ready').is_file() or (repo/'.source-ready').read_text()!=tc['engineSource'] or not engine_matches(c,repo,source): refresh_engine(c,root,tc)
    env=c.env(title_id,root); env['MACOSX_DEPLOYMENT_TARGET']='26.0'; env['J']=str(min(os.cpu_count() or 4,8))
    if target == 'ios':
        from ipa import environment
        env=environment(c,env)[0]
    chain_tools(c,repo,env,root)
    if target == 'macos':
        from offline_engine import bundled_revision
        # Provenance is recorded after computing the cache key.
        if revision := bundled_revision(c, info):
            identity['offlineEngine'] = revision
    atomic(root/'identity.json',identity)
    spec=importlib.util.spec_from_file_location('lumanx_upstream',repo/'scripts/build_ipa_from_nsp.py'); up=importlib.util.module_from_spec(spec); spec.loader.exec_module(up)
    sys.path.insert(0,str(repo/'dm/games')); import game
    game.HERE=repo/'dm/games'; gp=game.load(title_id)
    if dynamic and strategy['mode']=='registered' and strategy['version']!=gp.get('package'):
        from derived import select_registered
        gp=select_registered(gp,strategy['version'])
    ensure_chain_header(c,root,repo,env,tc,gp)
    c.buildGraph=Graph(source,root,g,tc,strategy,target);c.buildGraph.profile=gp
    class Bridge(up.Progress):
        def __init__(self): super().__init__('off')
        def stage(self,name,poll=None,**kw):
            super().stage(name,poll=poll,**kw)
            c.emit(resetProgress=True)
        def _out(self,text): pass
        def set(self,**kw):
            previous=self.cur.step if self.cur else None
            super().set(**kw)
            if self.cur:
                st=self.cur
                # A subphase can have a different unit or no measurable total.
                c.emit(message=st.step,done=st.done,total=None if st.est else st.total,unit=st.unit,resetProgress=previous!=st.step)
        def say(self,msg): c.emit('message',msg)
    up.PROG=Bridge(); up.run=container_runner(c,g)
    return root,repo,env,up,gp,key

def compile_host(c,up,repo,env,root,gp):
    host=up.build_mac_host(repo,root/'tools/dmhost',env,root/'logs',gp)
    c.run(['codesign','--force','--sign','-',host],root/'logs/sign.log',env)
    c.run(['codesign','--verify','--strict',host],root/'logs/sign.log',env)
    return host

def verified_captured_nros(c, upstream, patched):
    locate = getattr(upstream, 'captured_nros', None)
    if locate is None:
        return None
    expected = patched.with_name('nro_' + patched.name.removeprefix('patched_'))
    manifest = expected / 'nro.tsv'
    try:
        if expected.is_symlink():
            raise ValueError()
        if not expected.exists():
            return None
        if not expected.is_dir() or manifest.is_symlink() or not manifest.is_file():
            raise ValueError()
        folder = locate(patched)
        if folder is None:
            return None
        folder = Path(folder)
        if folder != expected:
            raise ValueError()
        captures = set()
        recorded = set()
        for row in manifest.read_text().splitlines():
            if not row or row.startswith(('#', 'refused')):
                continue
            name, sha, size, _, origin = row.split('\t', 4)
            if not re.fullmatch(r'nro[0-9]+', name) or not re.fullmatch(r'[a-f0-9]{64}', sha) or name in recorded:
                raise ValueError()
            image = folder / f'{name}.nro'
            if image.is_symlink() or not image.is_file() or image.stat().st_size != int(size):
                raise ValueError()
            c.check()
            if digest(image, lambda *_: c.check()) != sha:
                raise ValueError()
            recorded.add(name)
            if origin == 'capture':
                captures.add(name)
        if not captures or {p.stem for p in folder.glob('*.nro')} != recorded:
            raise ValueError()
    except (OSError, ValueError) as error:
        raise Failure('Captured NRO data failed validation. Re-create the NRO capture before preparing shaders.') from error
    return folder


def release_version_fields(packages, internal_version, profile_display):
    """Capture the selected release's display version before sources can be cleared."""
    result = {'internalVersion': internal_version}
    package = next((p for p in packages if p['type'] in ('base', 'update')
                    and f"v{p['version']}" == internal_version), {})
    for candidate, origin in ((package.get('display'), package.get('retailVersionSource', 'package')),
                              (profile_display, 'profile')):
        if isinstance(candidate, str) and re.fullmatch(r'[vV]?\d+\.\d+(?:\.\d+){0,2}', candidate.strip()):
            result.update(retailVersion=candidate.strip().lstrip('vV'), retailVersionSource=origin)
            break
    return result


def install(c,root,repo,gp,key,host,romfs,modules,shader,aoc=None,font=None):
    game_id=c.game()['id']
    dst=c.library/'games'/game_id; releases=dst/'releases'; releases.mkdir(parents=True,exist_ok=True)
    stage=dst/'install.partial'; shutil.rmtree(stage,ignore_errors=True); stage.mkdir()
    def cp(src,name):
        if src and Path(src).exists(): clone_tree(src,stage/name,c.progress)
    if Path(romfs).is_file(): clone(romfs,stage/'romfs.img',c.progress)
    else: cp(romfs,'romfs')
    cp(modules,'modules'); cp(aoc,'aoc')
    from runtime_payload import copy_shaders
    copy_shaders(c,shader,stage/'shaders',chain_of(repo,gp),gp.get('graphics','nvn'))
    clone(host,stage/'dmhost'); os.chmod(stage/'dmhost',0o755)
    (stage/'profile').mkdir()
    for name in ('shader_map.tsv', 'pso_manifest.tsv', 'pso_manifest.tsv.gz'):
        if gp.table(name).exists(): clone(gp.table(name),stage/'profile'/name)
    chain=chain_of(repo,gp)
    own=read(root/'identity.json',{}).get('preparation',{}).get('mode')=='derived'
    if own and gp.get('graphics','nvn')=='nvn':
        from derived import validate_tables
        validate_tables(shader,gp,chain)
        for name in ('c1_full.tsv','cb_extent.tsv'): clone(gp.table(name),stage/'profile'/name)
    elif gp.get('graphics','nvn') not in ('vulkan','gl'):
        generate_tables(c,repo,stage/'shaders'/('b-'+chain),lambda name:stage/'profile'/name,root/'logs/c1.log',c.env(gp.id,root))
        if not (stage/'profile/c1_full.tsv').read_text().startswith('# chain b-'+chain+' '): raise Failure('着色器常量表版本不一致。')
    if font: cp(font, 'font')
    elif gp.id == '0400D4201C6EA000' and (repo / 'dm/tools/make_shared_fonts.py').is_file():
        # Tennis's smaller font engine needs nxnative's reduced font set.
        c.run([sys.executable, repo / 'dm/tools/make_shared_fonts.py', stage / 'font'],
              root / 'logs/font.log', c.env(gp.id, root))
    else:
        (stage/'font').mkdir()
        fontpath=next((p for p in [Path('/System/Library/Fonts/Supplemental/Arial Unicode.ttf'),Path('/System/Library/Fonts/Helvetica.ttc')] if p.exists()),None)
        if not fontpath: raise Failure('找不到本机系统字体。')
        clone(fontpath,stage/'font/standard.ttf')
        c.run([sys.executable,repo/'dm/tools/make_ext_font.py',stage/'font/nintendo_ext.ttf'],root/'logs/font.log',c.env(gp.id,root))
    manifest={'schema':1,'gameId':game_id,'engine':read(root/'identity.json',{}).get('tools',{}).get('engine','external'),'cacheKey':key,'sourceHashes':read(root/'identity.json',{}).get('sources',[]),'chain':chain,'graphics':gp.get('graphics','nvn'),'version':gp.builds()[gp.get('package')]['display'],'inputConfig':read(root/'identity.json',{}).get('tools',{}).get('inputConfig',False),'created':time.time(),'preparationMode':'derived' if own else 'registered','pipeline':read(root/'identity.json',{}).get('pipeline')}
    if game_id != gp.id: manifest['titleId'] = gp.id
    manifest.update(release_version_fields(c.game()['packages'], gp.get('package'), manifest['version']))
    if revision := read(root/'identity.json',{}).get('offlineEngine'):
        manifest['offlineEngine'] = revision
    from incremental import runtime_inventory
    from compressed_assets import host_supports
    capable=host_supports(stage/'dmhost')
    manifest['assetCompressionReader']=1 if capable else 0
    requested=bool(c.game().get('assetCompressionRequested',False))
    if requested:
        if not capable:raise Failure('This engine cannot read compressed assets. Use a compression-capable bundled engine or turn compression off.')
        from asset_storage import convert_files
        convert_files(c,stage,True)
    manifest['assetCompression']=requested
    manifest['artifacts']=runtime_inventory(c,stage)
    atomic(stage/'manifest.json',manifest)
    validate_runtime(stage,gp)
    if (dst/'current').exists():
        from recovery import snapshot
        snapshot(c,game_id,'beforeVersionChange',optional=True)
    c.check()
    # A symlink switch is atomic; the old successful release remains intact on every failure.
    target=releases/(key+'-'+str(time.time_ns())); stage.rename(target)
    link=dst/'current.next'; link.unlink(missing_ok=True); link.symlink_to(target.relative_to(dst),target_is_directory=True); os.replace(link,dst/'current')
    return {'path':str(target),'cacheKey':key,'version':manifest['version']}

def validate_runtime(path,gp=None):
    path=Path(path); m=read(path/'manifest.json',{})
    romfs=path/'romfs.img' if (path/'romfs.img').is_file() else path/'romfs'
    if not (path/'dmhost').is_file() or not (romfs.is_file() or romfs.is_dir()): raise Failure('运行目录不完整。')
    mods=gp.words('modules') if gp else [p.name.split('.')[0] for p in (path/'modules').glob('*.patched.bin')]
    if gp and hasattr(gp, 'build_modules'):
        main = gp.builds().get(gp.get('package'), {}).get('main')
        mods = gp.build_modules().get(main, mods)
    if not mods: raise Failure('运行目录缺少代码模块。')
    for mod in mods:
        for ext in ('patched.bin','fixups.tsv','gates.tsv'):
            if not (path/'modules'/f'{mod}.{ext}').is_file(): raise Failure('重写代码模块不完整。')
    if romfs.is_file():
        from derived import module
        rfs=module(Path(__file__).resolve().parents[1]/'Engine/nxnative/dm/tools/romfs.py','lumanx_runtime_romfs')
        try:
            from compressed_assets import is_compressed,validate_romfs
            if is_compressed(romfs):
                if m.get('assetCompressionReader')!=1:raise ValueError('Compressed assets require a capable runtime')
                image=validate_romfs(rfs,romfs)
            else:image=rfs.Image(romfs)
            if gp and gp.get('romfs_marker'): image.find(gp.get('romfs_marker'))
        except FileNotFoundError: raise Failure('游戏资源缺少配置指定的文件。')
        except (OSError,ValueError): raise Failure('运行目录不完整。')
    elif gp and not (romfs/gp.get('romfs_marker')).exists(): raise Failure('游戏资源缺少配置指定的文件。')
    if m.get('graphics') in ('vulkan','gl'):
        api='vk' if m['graphics']=='vulkan' else 'gl'
        if not (path/'shaders'/api/(api+'_shaders.metallib')).is_file(): raise Failure('Vulkan 着色器库缺失。')
    else:
        if m.get('preparationMode')=='derived':
            from types import SimpleNamespace
            from derived import validate_tables
            validate_tables(path/'shaders',SimpleNamespace(id=m.get('titleId',m['gameId']),table=lambda name:path/'profile'/name),m['chain'])
        validate_library(path/'shaders',m['chain'])

def build(c,target='macos'):
    with c.lock('execution'), contextlib.ExitStack() as cleanup:
        g=c.game(); c.begin('验证游戏、工具链与缓存',1,10)
        root,repo,env,up,gp,key=prepare(c,g,target)
        if hasattr(getattr(up,'PROG',None),'watch'): cleanup.callback(up.PROG.watch,None)
        logs=root/'logs'; logs.mkdir(exist_ok=True); st=Stages(c,root,getattr(c,'buildGraph',None),getattr(c,'legacyStageInputs',None))
        strategy=read(root/'identity.json',{}).get('preparation',{})
        own=strategy.get('mode')=='derived'
        versions=strategy.get('versions') or list(dict.fromkeys(gp.words('shader_versions',gp.get('package'))+[gp.get('package')]))
        capture_gl=gp.get('shader_glslc_capture','off')=='on'; capture_vk=gp.get('shader_vk_capture','off')=='on'; vk=gp.get('graphics','nvn')=='vulkan'
        ms.plan(c,g,target,versions,gp,read(root/'identity.json',{}))
        base=next((x for x in g['packages'] if x['type']=='base' and x['version']==0),None)
        sources=list({x['path']:x for x in g['packages']}.values())
        source_paths={}
        remote_stamps={}
        nas_dumps={}
        ms.enter(c,'verify','校验游戏源文件');source_total=sum(x['size'] for x in sources);source_done=0
        for x in sources:
            c.check(); p=managed_sources.resolve(c,x); source_paths[x['path']]=p
            try:
                if x.get('nasSource'): remote_stamps[p]=managed_sources.stamp(p)
                tree = managed_sources.verify(c,x,p,lambda n,t:c.progress(source_done+n,source_total),
                                              nas=bool(x.get('nasSource')))
                if x.get('nasSource') and tree is not None: nas_dumps[x['path']] = tree['files']
            except OSError as error:
                if x.get('nasSource'): raise Failure(managed_sources.RECONNECT) from error
                raise
            source_done+=x['size']
        cleanup.enter_context(managed_sources.explain_disconnect(remote_stamps))
        needed=max(sum(x['size'] for x in sources),g.get('sourceExpandedSize',0))*2+(10 if target=='ios' else 3)*2**30
        if shutil.disk_usage(c.library).free<needed and not st.saved: raise Failure(f'准备游戏需要约 {needed/2**30:.0f} GB 可用空间。')
        dirs={}
        # Engines differ in extract()'s tail: 73150dd+ is
        # (nx, keys, ex, name, base, upd, logs, app, repo); earlier revisions
        # keep (nx, keys, ex, name, base, upd, dlc, logs, g) plus app=.
        # Tell them apart by parameter name and build the tail once.
        fields=list(signature(up.extract).parameters)
        modern=len(fields)>6 and fields[6]=='logs' and 'repo' in fields
        title=int(g.get('titleId',g['id']),16)
        extraction={} if modern else ({'app':title} if 'app' in fields else {})
        tail=[logs,title,repo] if modern else [None,logs,gp]
        for index,ver in enumerate(versions):
            update=next((x for x in g['packages'] if x['type']=='update' and f"v{x['version']}"==ver),None)
            upd=source_paths[update['path']] if update else None
            d=root/'extract'/ver; dirs[ver]=d
            if g.get('sourceKind')=='dump':
                import dump
                path=(update or base)['path']
                st.run('解包与合并 '+ver,[d],lambda: dump.extract(c,source_paths[path],d,nas_files=nas_dumps.get(path)),
                       milestone=f'unpack-{index}')
            elif g.get('sourceKind')=='nup':
                import nup
                package = next((p for p in g['packages'] if p['type'] in ('base', 'update') and f"v{p['version']}" == ver), None)
                if package is None: raise Failure('NUP 中缺少所需游戏版本。')
                source = source_paths[package['path']]
                st.run('解包与合并 '+ver,[d],lambda d=d,ver=ver,source=source:nup.extract(c,source,int(ver[1:]),d),milestone=f'unpack-{index}')
            else:
                st.run('解包与合并 '+ver,[d],lambda ver=ver,upd=upd: up.extract(c.nx(),c.keys,root/'extract',ver,source_paths[base['path']],upd,*tail,**extraction),milestone=f'unpack-{index}')
        if own:
            import derived
            gp,sources_info=derived.prepare_profile(c,st,up,gp,root,repo,env,dirs[strategy['version']],strategy['version'])
            if st.graph: st.graph.profile=gp
            c.emit('message','按实际游戏版本生成配置与着色器；可玩性仍需验证。')
        aoc=root/'aoc'; dlcs=[(int(x['titleId'],16),x['version'],source_paths[x['path']]) for x in g['packages'] if x['type']=='dlc']
        def dlc():
            if g.get('sourceKind')=='dump': dump.extract_dlc(c,[p for p in g['packages'] if p['type']=='dlc'],aoc,gp.id,nas_dumps=nas_dumps)
            elif g.get('sourceKind')=='nup': nup.extract_registered_dlc(c, g['packages'], aoc)
            elif dlcs: up.extract_aoc(c.nx(),c.keys,repo,root,int(gp.id,16),{'dlc':dlcs},logs)
            else: aoc.mkdir(); (aoc/'.empty').write_text('no DLC')
        st.run('处理 DLC',[aoc],dlc,milestone='dlc')
        managed_sources.check_stamps(remote_stamps)
        for package in sources:
            if package.get('nasSource') and package.get('sourceKind') == 'dump':
                managed_sources.verify(c,package,source_paths[package['path']],nas=True)
        patched=root/('patched_'+gp.get('package')); selected=dirs[gp.get('package')]
        def rewrite():
            up.rewrite(sys.executable, repo, selected / 'ExeFS', patched, env, logs, gp)
            verified_captured_nros(c, up, patched)

        nro_cache = patched.with_name('nro_' + patched.name.removeprefix('patched_'))
        rewrite_outputs = (nro_cache, nro_cache.with_name(nro_cache.name + '.key'))
        if own:
            rewrite_outputs += (patched.with_name(patched.name + '.key'),)
        st.run('重写原生代码', [patched], rewrite, milestone='rewrite',
               optional_paths=rewrite_outputs)
        # nxnative needs captured runtime NROs to read some RomFS archive indexes.
        if nro_dir := verified_captured_nros(c, up, patched):
            env = dict(env, DM_NRO_DIR=str(nro_dir))
        if own:
            gp = derived.check_after_rewrite(c, up, repo, root, env, gp, selected, patched, target)
            derived.seal_profile(st,gp)
            if st.graph: st.graph.profile=gp
            sh=derived.shaders(c,st,up,repo,root,env,gp,selected,patched,dirs,sources_info,target)
        else:
            if capture_gl: st.run('采集运行时 GLSLC 着色器',[selected/'glslc_capture'],lambda:up.capture_glslc(repo,dirs,gp.get('package'),patched,root,env,logs,gp),milestone='capture_gl')
            if capture_vk: st.run('采集运行时 Vulkan 着色器',[selected/'vk_capture'],lambda:up.capture_vk(repo,selected,patched,root,env,logs,gp) if hasattr(up,'capture_vk') else up.capture_shaders(repo,selected,patched,root,env,logs,gp,'vk'),milestone='capture_vk')
            sh=root/'shader'; sh.mkdir(exist_ok=True)
            if vk:
                from derived import romfs_source, dlc_sources
                roots=[romfs_source(selected)]+([selected/'vk_capture'] if capture_vk else [])+dlc_sources(aoc)
                def vulkan_shaders():
                    c.run([sys.executable,repo/'dm/gfx/tools/vk_shaders.py',*roots,sh]+(['--ios',sh/'ios'] if target=='ios' else []),logs/'vk_shaders.log',env)
                    if target=='ios':
                        from ipa import validate_shaders
                        validate_shaders(sh/'ios',gp,repo)
                st.run('转换并编译 Vulkan 着色器',[sh/'vk']+([sh/'ios'] if target=='ios' else []),vulkan_shaders,milestone='shaders')
            else:
                from derived import TABLES, detect_sources, oodle_decoder, romfs_source, dlc_sources, registered_shader_profile
                sources_info=detect_sources(up,repo,selected,gp)
                if st.graph: st.graph.decoder=any(sources_info.get(k,(False,))[0] for k in ('oodle_packs','ue_legacy'))
                if sources_info.get('ue_decode',(False,))[0]:
                    st.run('解码游戏着色器',[selected/'ue_shaders'],lambda:up.decode_ue_shaders(repo,dirs,gp.get('package'),patched,root,env,logs,gp))
                split_params = signature(up.split_shaders).parameters
                split_outputs = [sh/'pkg']
                split_dirs = list(dirs.values())
                split_options = {}
                if 'write_tables' in split_params and not gp.table('shader_map.tsv').is_file():
                    gp = registered_shader_profile(up, root, repo, env, gp, selected)
                    if st.graph: st.graph.profile = gp
                    split_dirs = [selected]
                    split_outputs.extend(gp.table(name) for name in (*TABLES, 'pso_pairs.tsv', 'geo_pairs.tsv'))
                    split_options['write_tables'] = True
                oodle=oodle_decoder(up,repo,root,env,gp,patched,sources_info)
                # Keep the old split API for external engines without decoder support.
                if oodle: split_options['oodle'] = oodle
                if 'dlc_roms' in split_params: split_options['dlc_roms'] = dlc_sources(aoc)
                # Upstream proves that only DLC-owned shader content changed before
                # invoking this callback. Preserve registered module fixes/settings.
                shader_profile=root/'shader-profiles'/gp.id
                dlc_proof=sh/'pkg.dlc.key'
                def derive_dlc_profile():
                    nonlocal gp
                    from derived import module
                    up.nacp=module(repo/'dm/tools/nacp.py','lumanx_nacp')
                    up.derive_profile(gp,shader_profile,gp.get('package'),selected,
                                      gp.words('modules'),shader_only=True)
                    gp=type(gp)(shader_profile)
                    env.update(DM_GAMES_DIR=str(shader_profile.parent),DM_GAMES_FIRST='1')
                    c.emit('message','Using verified DLC-only shader tables; registered module fixes are preserved.')
                    return gp
                registered_map = not split_options.get('write_tables')
                if registered_map and split_options.get('dlc_roms') and 'derive_dlc' in split_params:
                    split_options['derive_dlc'] = derive_dlc_profile
                roms = [romfs_source(d) for d in split_dirs] + [d/'glslc_capture' for d in split_dirs if (d/'glslc_capture').exists()]
                mains = [d/'ExeFS/main' for d in split_dirs]
                st.run('提取并核对着色器', split_outputs,
                       lambda: up.split_shaders(sys.executable, repo, roms, mains, sh/'pkg', env, logs, gp, **split_options),
                       milestone='extract', optional_paths=(shader_profile, dlc_proof))
                # A checkpoint can reuse the split without invoking its callback.
                # Stages verifies the generated profile and discards it before an invalidated split.
                if 'derive_dlc' in split_options and (shader_profile/'game.tsv').is_file():
                    gp=type(gp)(shader_profile)
                    env.update(DM_GAMES_DIR=str(shader_profile.parent),DM_GAMES_FIRST='1')
                if st.graph: st.graph.profile=gp
                def shaders():
                    progress=sh/'progress.json';progress.unlink(missing_ok=True)
                    benv=dict(env,DMSH_PROGRESS=str(progress))
                    if target=='ios': benv['IOSOUT']=str(sh/'ios')
                    compiler=repo/'dm/gfx/tools/dmsh_build.py'
                    feed=progress if compiler.is_file() and 'DMSH_PROGRESS' in compiler.read_text() else None
                    up.PROG.stage('iOS shaders' if target=='ios' else 'Mac shaders',poll=ShaderProgress(gp,repo,sh/'ios' if target=='ios' else sh/'cache',feed))
                    try: c.run([sys.executable,repo/'dm/gfx/tools/dmsh_build.py',sh/'pkg',sh/'cache'],logs/'dmsh_build.log',benv)
                    finally: up.PROG.watch(None)
                    if target=='ios':
                        from ipa import validate_shaders
                        validate_shaders(sh/'ios',gp,repo)
                st.run('转换并编译 Metal 着色器',[sh/'cache']+([sh/'ios'] if target=='ios' else []),shaders,milestone='shaders')
        managed_sources.check_stamps(remote_stamps)
        if target == 'ios':
            from ipa import package
            ms.enter(c,'ipa')
            result=package(c,root,repo,env,gp,selected,patched,sh/'ios',aoc,up=up)
            ms.record(c);return result
        st.run('编译 Mac 主程序',[root/'tools/dmhost'],lambda:compile_host(c,up,repo,env,root,gp),milestone='host')
        ms.enter(c,'install')
        current=c.library/'games'/g['id']/'current'
        ready=read(current/'manifest.json',{})
        if ready.get('cacheKey')==key and ready.get('artifacts'):
            try:
                from incremental import runtime_inventory
                validate_runtime(current,gp)
                if runtime_inventory(c,current)!=ready['artifacts']: raise Failure('运行目录不完整。')
            except Failure: pass
            else:
                ms.cached(c);c.emit('cache','已验证并复用完成阶段',done=1,total=1)
                ms.record(c);return {'path':str(current.resolve()),'cacheKey':key,'version':read(current/'manifest.json')['version']}
        from derived import romfs_source
        result=install(c,root,repo,gp,key,root/'tools/dmhost',romfs_source(selected),patched,sh if gp.get('graphics','nvn') in ('vulkan','gl') else sh/'cache',aoc)
        ms.record(c);return result

def migrate(c):
    with c.lock('execution'):
        g=c.game()
        if g['id']!='01007EF00011E000': raise Failure('首版迁移仅支持已有《旷野之息》Mac 构建目录。')
        c.begin('验证迁移来源',1,4); root,repo,env,up,gp,key=prepare(c,g)
        if not gp.table('shader_map.tsv').is_file():
            raise Failure('当前引擎在准备时生成着色器映射，无法校验旧构建的映射。请使用“准备游戏”重新构建。')
        src=Path(c.r['path']).resolve(); app=src/'ZeldaBreathOfTheWild.app/Contents/Resources'
        old=src/(g['id']+'_build'); m=read(src/'mac-work/build-manifest.json',{})
        chain=chain_of(repo,gp)
        oldchain=m.get('shader_chain','')
        if m.get('game')!=g['id'] or not re.fullmatch('[0-9a-f]{12}',oldchain): raise Failure('迁移来源没有有效的游戏与着色器构建记录。')
        patched=old/('patched_'+gp.get('package')); shader=old/'shader/cache'
        if not (app/'romfs'/gp.get('romfs_marker')).exists(): raise Failure('迁移目录缺少完整 Mac 游戏资源。')
        for mod,bid in gp.builds()[gp.get('package')].items():
            if mod=='display': continue
            f=patched/(mod+'.fixups.tsv')
            if not f.is_file() or bid not in f.read_text()[:4096]: raise Failure('迁移代码模块构建标识不匹配。')
        testmanifest={'chain':oldchain,'graphics':'nvn'}
        # Validate reflection, modules and resources before accepting the legacy cache.
        check=root/'migration-check'; shutil.rmtree(check,ignore_errors=True); check.mkdir()
        for name,p in [('dmhost',src/'ZeldaBreathOfTheWild.app/Contents/MacOS/dmhost'),('romfs',app/'romfs'),('modules',patched),('shaders',shader)]: (check/name).symlink_to(p)
        atomic(check/'manifest.json',testmanifest); validate_runtime(check,gp)
        if up.data_rows((app/'profile/shader_map.tsv').read_bytes()) != up.data_rows(gp.table('shader_map.tsv').read_bytes()): raise Failure('迁移来源的着色器映射表与当前配置不同。')
        if oldchain != chain:
            c.begin('为当前工具链更新着色器缓存',2,5)
            current=c.library/'games'/g['id']/'current'
            if read(current/'manifest.json',{}).get('chain')==chain:
                validate_runtime(current,gp);shader=current/'shaders'
            else:
                pkg=old/'shader/pkg'
                if not pkg.is_dir(): raise Failure('工具链已变化且迁移目录没有着色器包，请执行正常准备流程。')
                out=root/'migration-shader';out.mkdir(exist_ok=True)
                up.PROG.stage('migrate shaders',poll=ShaderProgress(gp,repo,out))
                try:c.run([sys.executable,repo/'dm/gfx/tools/dmsh_build.py',pkg,out],root/'logs/migration-shaders.log',dict(env,DMSH_PREFILL=str(shader)))
                finally:up.PROG.watch(None)
                shader=out
        c.begin('复用已验证资源')
        c.emit('message','源目录保持原样；运行版本使用克隆副本。')
        c.begin('重新编译配置化 Mac 主程序'); host=compile_host(c,up,repo,env,root,gp)
        c.begin('安装独立运行版本')
        return install(c,root,repo,gp,key,host,app/'romfs',patched,shader,app/'aoc',app/'font')

# nn::settings::LanguageCode values; no arbitrary host locale or UI language tags.
GAME_LANGUAGES=frozenset(('ja','en-US','fr','de','it','es','zh-CN','ko','nl','pt','ru','zh-TW','en-GB','fr-CA','es-419','zh-Hans','zh-Hant','pt-BR'))

def launch(c):
    language=c.r.get('gameLanguage','zh-Hans')
    if not isinstance(language,str) or language not in GAME_LANGUAGES:
        raise Failure('游戏语言代码无效，请在游戏详情中重新选择启动语言。')
    from toolchain import require_launch_environment
    require_launch_environment(c)
    with c.lock('execution'):
        from nas_play import launch_paths
        g=c.game(); current=c.library/'games'/g['id']/'current'
        runtime,host,modules=launch_paths(c,g,current)
        if runtime == current: validate_runtime(runtime)
        c.begin('游戏运行中',1,1)
        save=c.library/'saves'/g['id']; temp=c.library/'temp'/g['id']; pso=c.library/'games'/g['id']/'pso_user/pipelines.tsv'
        for p in (save,temp,pso.parent): p.mkdir(parents=True,exist_ok=True)
        config=c.r.get('inputConfig') or read(c.library/'mappings'/f"{g['id']}.json") or read(c.private/'default-input.json')
        if read(runtime/'manifest.json',{}).get('inputConfig') is False: config=None
        if config:
            from input_config import validate
            validate(config); cfg=c.private/'runtime-input'/f'{g["id"]}.json'; atomic(cfg,config)
        else: cfg=None
        env=c.env(g.get('titleId',g['id']),temp); env.update(DM_WINDOW='1',DM_AUDIO='1',DM_LANG=language,DM_ROMFS=str(runtime/'romfs'),DM_SAVE=str(save),DM_TEMP=str(temp),DM_AOC_DIR=str(runtime/'aoc'),DM_FONT_DIR=str(runtime/'font'),DM_MSL_DIR=str(runtime/'shaders'),DM_NVN_SHMAP=str(runtime/'profile/shader_map.tsv'),DM_PSO_USER=str(pso))
        if (runtime/'romfs.img').is_file(): env['DM_ROMFS']=str(runtime/'romfs.img')
        env['DM_ASSET_ZSTD_LIBRARY']=str(c.runtime/'lib/libzstd.1.dylib')
        if cfg: env['DM_INPUT_CONFIG']=str(cfg)
        # Always override inherited state; native controller policy is independent
        # of the optional keyboard/mouse mapping interface. Missing file = labels.
        env['DM_CONTROLLER_LAYOUTS']=str(c.private/'controller-layouts.json')
        log=c.private/'logs'/f'game-{g["id"]}.log'
        try: c.run([host,modules],log,env,cwd=temp)
        except Failure as error:
            with log.open('rb') as f:
                f.seek(max(0,log.stat().st_size-16384)); tail=f.read().decode(errors='replace')
            summary='游戏进程异常退出，启动器仍可使用。请查看日志或重试。'
            if 'no Metal device' in tail: summary='系统未提供可用的 Metal 设备。请确认使用 Apple Silicon 并在本机图形会话中启动。'
            elif 'chain' in tail and ('mismatch' in tail or 'expected' in tail): summary='运行时着色器链不一致，请重新准备游戏。'
            elif 'unimplemented' in tail or '[RED]' in tail: summary='游戏运行遇到引擎兼容问题。请查看日志；实验性配置可能尚不能正常运行。'
            raise Failure(summary,error.diagnostic)
        return {'gameId':g['id']}


# Storage maintenance changes no producer inputs or stage fingerprints.
build = __import__('compact_cache').after_build(build)
# Retention changes no stage inputs and must not invalidate compiler caches.
build = __import__('recovery').after_build(build)
