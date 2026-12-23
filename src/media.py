from __future__ import annotations

import datetime
import fnmatch
import glob
import mimetypes
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, Iterable

import webvtt

try:
    from anki.utils import is_win
except ImportError:
    from anki.utils import isWin as is_win  # type: ignore

from aqt.main import AnkiQt

from . import consts
from .db import DB


def set_media_folder(path: str | Path) -> None:
    if consts.MEDIA_PATH.exists():
        consts.MEDIA_PATH.rmdir()
    if is_win:
        subprocess.run(
            'mklink /J "{}" "{}"'.format(str(consts.MEDIA_PATH), str(path)),
            check=True,
            shell=True,
        )
    else:
        os.link(path, consts.MEDIA_PATH)


class Media:
    path: Path
    subtitles: list[Path]

    def __init__(
        self,
        path: Path,
        web_base: str = "",
        start: float = 0,
        end: float = 0,
        subtitles: list[Path] | None = None,
    ) -> None:
        self.path = path
        self.web_base = web_base
        self.start = start
        self.end = end
        if subtitles is None:
            # Fall back to scanning the whole tree for this single video. Callers
            # that build many Media at once should pass a pre-scanned list instead
            # (see get_all_media / get_matching_media) to avoid re-walking the tree.
            subtitles = match_subtitles(consts.MEDIA_PATH.rglob("*.vtt"), path.stem)
        self.subtitles = subtitles

    def to_playlist_entry(self) -> dict:
        """Convert to the JSON structure expected by videojs-playlist"""
        sources = [
            {
                "src": self.web_base + str(self.path.relative_to(consts.MEDIA_PATH)),
                "type": mimetypes.guess_type(self.path.as_uri())[0],
            }
        ]
        text_tracks = []
        for subtitle in self.subtitles:
            text_tracks.append(
                {
                    "src": self.web_base + str(subtitle.relative_to(consts.MEDIA_PATH)),
                    "kind": "captions",
                    "srclang": "en",
                    "label": "English",
                }
            )
        return {
            "sources": sources,
            "textTracks": text_tracks,
            "startTime": self.start,
            "endTime": self.end,
        }


@dataclass
class Subtitle:
    text: str
    start: datetime.time
    end: datetime.time
    video: str


def match_subtitles(vtt_paths: Iterable[Path], stem: str) -> list[Path]:
    """Return the subtitle files belonging to a video with the given stem.

    This mirrors the previous per-video ``rglob(f"*{stem}*.vtt")`` match, but runs
    against an already-collected list of ``.vtt`` paths so the media tree only has
    to be walked once per operation instead of once per video.
    """
    pattern = f"*{glob.escape(stem)}*.vtt"
    return [p for p in vtt_paths if fnmatch.fnmatch(p.name, pattern)]


def get_all_media() -> list[Media]:
    media_list = []
    # Walk the tree once and reuse the subtitle listing for every video, instead of
    # re-scanning the whole media folder inside each Media (which was O(videos * tree)).
    vtt_paths = list(consts.MEDIA_PATH.rglob("*.vtt"))
    # TODO: support more formats
    for path in consts.MEDIA_PATH.rglob("*.webm"):
        media_list.append(Media(path, subtitles=match_subtitles(vtt_paths, path.stem)))
    return media_list


def get_matching_media(mw: AnkiQt, db: DB, text: str) -> list[Media]:
    media_list = []
    web_base = f"/_addons/{mw.addonManager.addonFromModule(__name__)}/user_files/{consts.MEDIA_PATH.name}/"
    vtt_paths = list(consts.MEDIA_PATH.rglob("*.vtt"))
    for video, start, end in db.search(text):
        path = consts.MEDIA_PATH / video
        media_list.append(
            Media(path, web_base, start, end, match_subtitles(vtt_paths, path.stem))
        )
    return media_list


def parse_webvtt_timestamp(timestamp: str) -> datetime.time:
    return datetime.datetime.strptime(timestamp, "%H:%M:%S.%f").time()


def get_all_subs() -> list[Subtitle]:
    subtitles = []
    media_list = get_all_media()
    for media in media_list:
        for subtitle_file in media.subtitles:
            for caption in webvtt.read(subtitle_file):
                subtitles.append(
                    Subtitle(
                        caption.text,
                        parse_webvtt_timestamp(caption.start),
                        parse_webvtt_timestamp(caption.end),
                        str(media.path.relative_to(consts.MEDIA_PATH)),
                    )
                )
    return subtitles


def get_media_sub(media_file: str) -> Generator[Subtitle, None, None]:
    media = Media(consts.MEDIA_PATH / media_file)
    if not media.subtitles:
        return

    subtitle_file = media.subtitles[0]
    for caption in webvtt.read(subtitle_file):
        yield Subtitle(
            caption.text,
            parse_webvtt_timestamp(caption.start),
            parse_webvtt_timestamp(caption.end),
            media.path.name,
        )
