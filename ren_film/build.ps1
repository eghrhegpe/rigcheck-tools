# Run from the assets-3d-model root. Requires Python with numpy, Pillow,
# moderngl plus FFmpeg on PATH. Optional local packages in .work/promo/lib.
param([string]$Blender = 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe',[switch]$SplitOnly)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
if (!$SplitOnly) {
    & $Blender -b --factory-startup --python-exit-code 1 -P "$PSScriptRoot/ren_pose.py"
    python "$PSScriptRoot/film.py"
}
$dir='.work/promo'
$film="$dir/RigCheck-Ren.mp4"
foreach ($part in @(@('generation',5,25),@('binding',30,30))) {
    $fade=$part[2]-0.45
    ffmpeg -loglevel error -y -ss $part[1] -i $film -t $part[2] -af "afade=in:d=0.15,afade=out:st=${fade}:d=0.45" -c:v libx264 -preset veryfast -crf 16 -c:a aac -movflags +faststart "$dir/$($part[0]).mp4"
}
ffmpeg -loglevel error -y -i $film -vf 'fps=1/5,scale=480:270,tile=3x4' -frames:v 1 -q:v 2 "$dir/Ren-preview.jpg"

