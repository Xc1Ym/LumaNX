"""Read-only logical file sizes for the game details; never follow library links."""
import os
from pathlib import Path
import stat
from core import Failure


def file_bytes(c, paths):
    """Count each file path once, excluding symlinks (including parent links).

    Logical bytes match file lengths, not reclaimable APFS blocks. Clones and
    compression mean the latter cannot be inferred by adding file lengths.
    Missing paths use zero; an unreadable tree is unknown rather than empty.
    """
    seen=set();total=0
    try:
        for path in paths:
            path=Path(path)
            relative=path.relative_to(c.library)
            if '..' in relative.parts: return None
            parent=c.library
            if parent.is_symlink(): return None
            for part in relative.parts:
                parent=parent/part
                if parent.is_symlink(): break
            else:
                pending=[path]
                while pending:
                    c.check();entry=pending.pop()
                    if entry in seen: continue
                    seen.add(entry)
                    try: info=entry.lstat()
                    except FileNotFoundError: continue
                    if stat.S_ISREG(info.st_mode): total+=info.st_size
                    elif stat.S_ISDIR(info.st_mode):
                        with os.scandir(entry) as children:
                            pending.extend(Path(child.path) for child in children)
        return total
    except (OSError,ValueError): return None


def describe(c, game):
    game_id=game['id']
    if len(game_id)!=16 or any(ch not in '0123456789abcdefABCDEF' for ch in game_id): return {}
    source_paths=[c.library/p['path'] for p in game['packages']]
    # Include unreferenced managed files left in this game's source directory.
    source_paths.append(c.library/'sources'/game_id)
    values=dict(managedSources=file_bytes(c,source_paths),
                buildCache=file_bytes(c,[c.library/'cache'/game_id]),
                gameFiles=file_bytes(c,[c.library/'games'/game_id]))
    values['total']=sum(values.values()) if all(v is not None for v in values.values()) else None
    return values


def package_contents(c, game):
    """Fill old catalogues from metadata, without rewriting or unpacking sources."""
    import nup
    grouped={}
    for p in game['packages']:
        if p.get('contentSize') is not None: continue
        kind=p.get('sourceKind',game.get('sourceKind'))
        if kind=='dump':
            value=p.get('size') if p.get('nasSource') else file_bytes(c,[c.library/p['path']])
            if value is not None: p.update(contentSize=value,contentSizeKind='expanded')
        elif kind=='nup': grouped.setdefault(p['path'],[]).append(p)
    for path,packages in grouped.items():
        # opened() checks format and TOC integrity; package_sizes reads only TOC.
        if file_bytes(c,[c.library/path]) in (None,0): continue
        try:
            with nup.opened(c,c.library/path) as (parser,container):
                nup.apply_package_sizes(c,parser,container,packages)
        except Failure:
            # Offline/missing/unsupported sources keep the rest of the library usable.
            continue


def refresh_archive_sizes(c):
    """Upgrade old NSP/XCI sizes once, without copying or hashing large sources."""
    if not c.keys.is_file(): return
    from library import inspect,container_packages
    cat=c.catalog()
    pending={p['path'] for g in cat['games'] if not g.get('hidden') for p in g['packages']
             if p.get('sourceKind',g.get('sourceKind')) not in ('dump','nup')
             and 'contentSize' not in p and not p.get('contentSizeChecked')}
    for relative in sorted(pending):
        path=c.library/relative
        if file_bytes(c,[path]) in (None,0): continue
        try:
            packages=container_packages(inspect(c,path))
        except Failure: continue
        sizes={(p['titleId'],p['version'],p['type']):p for p in packages}
        with c.lock():
            latest=c.catalog()
            for game in latest['games']:
                for p in game['packages']:
                    if p['path']!=relative: continue
                    match=sizes.get((p['titleId'],p['version'],p['type']))
                    if match is None: continue
                    p['contentSizeChecked']=True
                    if type(match.get('contentSize')) is int and match['contentSize']>=0:
                        p.update(contentSize=match['contentSize'],contentSizeKind='archives')
            c.save_catalog(latest)
