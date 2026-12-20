"""ren_film/chapters.py — 为第一集成片写入章节元数据并生成预览拼图（离线媒体脚本）。"""
from pathlib import Path
import sys, wave, math

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proc_io import run_capture

from PIL import Image
out=Path('.work/g01')
ends=[0]
for i in range(22):
    with wave.open(str(out/f'{i}.wav')) as f:
        ends.append(ends[-1]+500*math.ceil((f.getnframes()/f.getframerate()+.64)*2))
meta=[';FFMETADATA1','title=RigCheck 第一集｜关掉贴图，还剩什么？']
for a,b,title in [(0,1,'关掉贴图，还剩什么？'),(1,6,'立绘如何变成三视图'),(6,12,'白模究竟能看出什么'),(12,18,'整模、拆件与 UV 检查'),(18,19,'材质文件的旧路径'),(19,22,'再看这双眼睛')]:
    meta+=['[CHAPTER]','TIMEBASE=1/1000',f'START={ends[a]}',f'END={ends[b]}','title='+title]
(out/'chapters.txt').write_text('\n'.join(meta),encoding='utf8')
movie=out/'EP01.mp4'
def ff(*args):
    run_capture(['ffmpeg','-loglevel','error','-y',*args],check=True, inherit=True)
ff('-i',out/'RigCheck-EP01.mp4','-i',out/'chapters.txt','-map_metadata','1','-map_chapters','1','-codec','copy','-movflags','+faststart',movie)
preview=Image.new('RGB',(1440,810))
for j,i in enumerate([0,3,4,6,9,10,14,17,19]):
    ff('-ss',str((ends[i]*.24+ends[i+1]*.76)/1000 if i else ends[1]*.00048),'-i',movie,'-frames:v','1','-vf','scale=480:270',out/'shot.png')
    preview.paste(Image.open(out/'shot.png'),(j%3*480,j//3*270))
preview.save(out/'preview.jpg',quality=94)
print(ends)
