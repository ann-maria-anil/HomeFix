from pathlib import Path
from shutil import copyfileobj

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Install bundled public catalogue photos without overwriting uploaded files."

    def handle(self, *args, **options):
        assets = Path(__file__).resolve().parents[2] / "fixtures" / "service_images"
        images = sorted(path for path in assets.glob("*") if path.suffix.lower() in {".jpg", ".png"})
        if not images:
            raise CommandError("No bundled catalogue photos were found.")
        directory = Path(settings.MEDIA_ROOT) / "services"
        directory.mkdir(parents=True, exist_ok=True)

        installed = 0
        for image in images:
            try:
                with image.open("rb") as source, (directory / image.name).open("xb") as target:
                    copyfileobj(source, target)
            except FileExistsError:
                continue
            installed += 1
        self.stdout.write(self.style.SUCCESS(
            f"Installed {installed} photos; kept {len(images) - installed} existing files."
        ))
