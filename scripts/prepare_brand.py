"""Create icon formats without changing the supplied lily artwork."""
import argparse
import shutil
from pathlib import Path
from PIL import Image, ImageOps, ImageChops

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'src/bumo/assets/web/brand'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--android-only', action='store_true', help='Generate the larger launcher icon only')
    args = parser.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    original = DEST / 'lily-original.jpg'
    if args.image.resolve() != original.resolve():
        shutil.copy2(args.image, original)
    with Image.open(original) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        icon = Image.new('RGB', (512,512), 'white')
        mask = ImageChops.difference(image, Image.new('RGB', image.size, 'white')).convert('L').point(lambda value: 255 if value > 32 else 0)
        bounds = mask.getbbox()
        subject = image.crop(bounds) if bounds else image
        size = 420 if args.android_only else 366
        fitted = ImageOps.contain(subject, (size,size), Image.Resampling.LANCZOS)
        icon.paste(fitted, ((512-fitted.width)//2, (512-fitted.height)//2))
        icon.save(DEST / ('lily-android.png' if args.android_only else 'lily-icon.png'), optimize=True)
        if not args.android_only:
            icon.save(DEST / 'lily.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
    print('Brand icon formats prepared; original retained')


if __name__ == '__main__':
    main()
