from pathlib import Path
p=Path('payload')
lines=['!macro removeFiles sub']
for f in sorted(p.rglob('*'),key=lambda x:-len(x.parts)):
 cmd='RMDir' if f.is_dir() else 'Delete'
 lines.append(' '+cmd+' "$INSTDIR\\${sub}\\'+str(f.relative_to(p))+'"')
lines+=[' Delete "$INSTDIR\\${sub}\\lab.flag"',' RMDir "$INSTDIR\\${sub}"','!macroend']
Path('remove.nsh').write_text('\n'.join(lines),encoding='utf-8-sig')
