"""Verify or publish identical public main trees while preserving both histories.

Run from a clean public checkout:
    python tools/sync_public_mirrors.py
    python tools/sync_public_mirrors.py --publish
Release binaries must be uploaded to both services separately.
"""
from pathlib import Path
import argparse
import json
import subprocess

GITHUB='https://github.com/Jacklove331-source/OnmyojiAutoScript-Android.git'
GITCODE='https://gitcode.com/wrsndm1/OnmyojiAutoScript-Android.git'
ROOT=Path(__file__).resolve().parents[1]

def git(*args,input=None):
    result=subprocess.run(['git','-C',str(ROOT),*args],input=input,text=True,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if result.returncode:
        raise RuntimeError('Git operation failed: '+args[0])
    return result.stdout.strip()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish',action='store_true')
    args=parser.parse_args()
    if git('status','--porcelain','--untracked-files=normal'):
        raise SystemExit('Commit or preserve local changes before publishing.')
    source=git('rev-parse','HEAD')
    source_tree=git('rev-parse',source+'^{tree}')
    state={}
    for name,url in [('github',GITHUB),('gitcode',GITCODE)]:
        git('fetch','--no-tags',url,'main')
        head=git('rev-parse','FETCH_HEAD')
        tree=git('rev-parse',head+'^{tree}')
        if args.publish and tree!=source_tree:
            if name=='github':
                commit=source
            else:
                message='chore: synchronize Android public content\n\nSource GitHub commit: '+source+'\n'
                commit=git('commit-tree',source_tree,'-p',head,'-F','-',input=message)
            git('push',url,commit+':refs/heads/main')
            git('fetch','--no-tags',url,'main')
            head=git('rev-parse','FETCH_HEAD')
            tree=git('rev-parse',head+'^{tree}')
        state[name]={'commit':head,'tree':tree,'matches_source':tree==source_tree}
    print(json.dumps({'source_tree':source_tree,'mirrors':state},indent=2))
    if not all(item['matches_source'] for item in state.values()):
        raise SystemExit(1)

if __name__=='__main__':
    main()
