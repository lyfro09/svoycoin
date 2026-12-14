from dataclasses import replace
from io import BytesIO
from unittest import TestCase

from PIL import Image, ImageChops

from svoycoin import rules
from svoycoin.render import Canvas, Person, RenderData, render, roulette_gif, wheel_stop_angle

from .helpers import Fixture


class CardRendering(TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)

    def render(self, session, owner=None):
        f = self.f
        owner = owner or Person("Гость 67")
        values = RenderData(session, owner, f.balance(), f.config, f.now, account=f.service.account(1, 2))
        return render(values)

    def test_avatars_balances_and_names_drive_the_png(self):
        s = self.f.open("hub")
        palette = Image.new("RGB", (36, 36), "green")
        buffer = BytesIO()
        palette.save(buffer, "PNG")
        baseline = self.render(s)
        named = self.render(s, Person("Другой ник"))
        fallback = self.render(s, Person("Гость 67", b"invalid image bytes"))
        actual_avatar = self.render(s, Person("Гость 67", buffer.getvalue()))
        self.assertNotEqual(baseline, named)
        self.assertEqual(baseline, fallback)
        self.assertNotEqual(baseline, actual_avatar)
        self.f.open("daily")
        self.assertNotEqual(baseline, self.render(s))
        with Image.open(BytesIO(baseline)) as im:
            self.assertEqual((im.format, im.size), ("PNG", (1280, 720)))
            self.assertEqual(im.resize((360, 203)).size, (360, 203))

    def test_long_nickname_fits_by_rendered_pixel_width(self):
        c = Canvas()
        before = c.image.copy()
        c.text((40, 100), "ДлинноеИмя" * 20, 45, width=205)
        self.assertLessEqual(ImageChops.difference(before, c.image).getbbox()[2], 245)

    def test_profile_scenes_frames_and_live_game_statistics(self):
        f = self.f
        profile = f.open("profile")
        base = self.render(profile)
        settings = f.act(profile, "settings")
        scenes = set()
        for key in ("paper", "olive", "graphite"):
            settings = f.act(settings, "background", key)
            with Image.open(BytesIO(self.render(settings))) as im:
                scenes.add(im.crop((920, 100, 1200, 600)).tobytes())
        self.assertEqual(len(scenes), 3)
        settings = f.act(settings, "frame", "chalk")
        profile = f.act(settings, "back")
        self.assertNotEqual(base, self.render(profile))
        before = self.render(profile)
        f.act(f.act(f.draft("coin", choice="heads"), "confirm"), "flip")
        with Image.open(BytesIO(before)) as first, Image.open(BytesIO(self.render(profile))) as last:
            bars = (94, 580, 665, 600)
            self.assertNotEqual(first.crop(bars).tobytes(), last.crop(bars).tobytes())

    def test_accents_are_jade_and_roulette_keeps_game_colors(self):
        f = self.f
        hub = f.open("hub")
        mines = f.act(f.act(f.draft("mines"), "confirm"), "cell0")
        for screen in (hub, mines):
            with self.subTest(screen=screen.kind), Image.open(BytesIO(self.render(screen))) as im:
                red, green, _ = im.split()
                self.assertGreater(sum(ImageChops.subtract(green, red).histogram()[80:]), 500)
        f.act(mines, "cash")
        wheel = f.act(f.draft("roulette", choice="red"), "confirm")
        with Image.open(BytesIO(self.render(wheel))) as im:
            red, green, _ = im.split()
            self.assertGreater(sum(ImageChops.subtract(red, green).histogram()[65:]), 500)

    def test_roulette_animation_stops_on_stored_pocket(self):
        f = self.f
        f.rng.number = 32
        screen = f.act(f.draft("roulette", choice="red"), "confirm")
        for i, number in enumerate(rules.WHEEL):
            angle = wheel_stop_angle(number) + i * 360 / len(rules.WHEEL)
            self.assertAlmostEqual((angle + 180) % 360 - 180, 0)
        data = RenderData(screen, Person("Гость"), f.balance(), f.config, f.now)
        f.rng.number = 17
        with Image.open(BytesIO(roulette_gif(data, 1))) as animation:
            self.assertEqual(animation.format, "GIF")
            self.assertGreater(animation.n_frames, 8)
            self.assertNotIn("loop", animation.info)
            first = animation.convert("RGB")
            animation.seek(animation.n_frames - 1)
            last = animation.convert("RGB")
            for frame, green_pocket in ((first, True), (last, False)):
                pixels = (frame.getpixel((x, y)) for x in range(222, 234) for y in range(103, 140))
                colored = sum(g > r + 18 if green_pocket else r > g + 18 for r, g, _ in pixels)
                self.assertGreater(colored, 100)
        self.assertEqual(f.rng.draws, 1)

    def test_dealer_hole_card_does_not_change_live_png_but_changes_final(self):
        f = self.f
        s = f.act(f.draft("blackjack"), "confirm")
        changed = replace(s, state=s.state | {"dealer": [s.state["dealer"][0], "AH"]})
        self.assertEqual(self.render(s), self.render(changed))
        s = f.act(s, "stand")
        changed = replace(s, state=s.state | {"dealer": ["QS", "AH"]})
        self.assertNotEqual(self.render(s), self.render(changed))

    def test_mine_positions_are_hidden_until_final(self):
        f = self.f
        s = f.act(f.draft("mines"), "confirm")
        self.assertEqual(self.render(s), self.render(replace(s, state=s.state | {"mines": [1, 2, 3]})))
        opened = f.act(s, "cell0")
        self.assertNotEqual(self.render(s), self.render(opened))
        s = f.act(opened, "cash")
        self.assertNotEqual(self.render(s), self.render(replace(s, state=s.state | {"mines": [1, 2, 3]})))
