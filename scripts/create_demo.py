"""Create synthetic media only inside the ignored project demo-media directory."""
from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[1] / 'demo-media'
root.mkdir(exist_ok=True)
for n in range(24):
    image = Image.new('RGB', (1920, 1080), (15 + n * 6, 25 + n * 3, 65 + n * 4))
    draw = ImageDraw.Draw(image)
    draw.rectangle((100 + n * 20, 220, 800 + n * 20, 820), fill=(70, 160, 180))
    draw.text((80, 70), f'EVENT HORIZON — SYNTHETIC FRAME {n + 1:02}\nNo personal media', fill='white', font_size=52)
    image.save(root / f'PXL_20260614_12{n:02}00123.jpg')
print(root)
