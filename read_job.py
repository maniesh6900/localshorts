import json, urllib.request
d = json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/jobs/7649cbab6f8b', timeout=20))
for e in d['log']: print('log:', e['message'][:160])
print('title:', d['title'], 'duration', d['duration'])
for c in d['clips']:
    print('---')
    print(c['start'],'->',c['end'],'dur',c['duration'],'score',c['source'])
    print('title:',c['title']); print('hook :',c['hook']); print('cap  :',c['caption'][:80])
    print('url  :',c['url'], '| thumb', c['thumbnail'])
    print('text :',c['transcript'][:130])