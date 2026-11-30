"""Embed shared UI preferences in existing served assets; no server restart needed."""
from pathlib import Path
import re
web=Path(__file__).resolve().parents[1]/'web'
js='\n'.join((web/'shared'/name).read_text() for name in ('preferences.js','workspace-controls.js','workspace-shell.js'))
css=(web/'shared/preferences.css').read_text()
entries=set();styles=set()
for page in web.glob('*.html'):
    html=page.read_text()
    scripts=re.findall(r'<script[^>]+src="([^"]+)"',html)
    if scripts:entries.add(scripts[0].split('?')[0].lstrip('/'))
    styles.update(x.split('?')[0].lstrip('/') for x in re.findall(r'<link[^>]+href="([^"]+\.css)"',html))
for names,content in ((entries,js),(styles,css)):
    for name in names:
        p=web/name
        text=p.read_text().split('/* SHARED UI PREFERENCES */')[0].rstrip()
        # Insert JS ahead of page initialization so other failures cannot hide settings.
        if name.endswith('.js'):
            old='/* END SHARED UI PREFERENCES */'
            if old in text:text=text.split(old,1)[1].lstrip()
            p.write_text('/* UI PREFERENCES ENTRY */\n'+content+'\n'+old+'\n'+text+'\n')
        else:p.write_text(text+'\n/* SHARED UI PREFERENCES */\n'+content)

# The dataset page uses its own inline script and stylesheet.
p=web/'camera-dataset.html'
text=p.read_text()
text=re.sub(r'/\* DATASET PREFERENCES START \*/.*?/\* DATASET PREFERENCES END \*/', '', text, flags=re.S)
text=text.replace('</style>', '/* DATASET PREFERENCES START */'+css+'/* DATASET PREFERENCES END */</style>',1)
text=text.replace('<script>', '<script>/* DATASET PREFERENCES START */'+js+'/* DATASET PREFERENCES END */',1)
p.write_text(text)
