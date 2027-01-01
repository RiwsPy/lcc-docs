from __future__ import annotations

from dataclasses import fields
import json
from json import JSONDecodeError
import logging
import os
import re

from i18n import LANGUAGE_DEFAULT, current_language
from models.mod import Mod, ModStatus
from settings import DB_PATH

logger = logging.getLogger(__name__)

github_url_prefix = "https://github.com/"


class ModList(list[Mod]):
    def get_last_added(self, nb: int = 10) -> ModList:
        not_hidden_mods = [mod for mod in self if ModStatus.HIDDEN not in mod.status]
        return self.__class__(not_hidden_mods[-nb:][::-1])

    def get_last_updated(self, nb: int = 10) -> ModList:
        active_mods = [
            mod for mod in self if not mod.status & {ModStatus.UNRELEASED, ModStatus.HIDDEN}
        ]
        active_mods.sort(key=lambda x: x.last_update)
        return self.__class__(active_mods[-nb:][::-1])

    def get_missing(self) -> ModList:
        return self.__class__(
            mod
            for mod in self
            if ModStatus.MISSING in mod.status and ModStatus.EMBED not in mod.status
        )

    def get_without_author(self) -> ModList:
        return self.__class__(
            mod for mod in self if not mod.authors and ModStatus.HIDDEN not in mod.status
        )

    def get_without_tp2(self) -> ModList:
        return self.__class__(
            mod
            for mod in self
            if not mod.tp2 and not mod.status & {ModStatus.HIDDEN, ModStatus.UNRELEASED}
        )


class ModManager:
    mod_filename: str = "mods.json"
    mod_filename_lang: str = "mods_{lang}.json"

    @classmethod
    def get_language_filename(cls, language: str | None = None) -> str:
        if language is None:
            language = current_language()
        if language:
            return cls.mod_filename_lang.format(lang=language)
        return cls.mod_filename

    @classmethod
    def load(cls, language: str | None = None) -> list[dict]:
        filename = cls.get_language_filename(language=language)

        try:
            with open(DB_PATH / filename, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError as e:
            logging.error(f"File not found {DB_PATH / filename}")
            raise e
        except JSONDecodeError as e:
            logging.error(f"Error decoding {DB_PATH / filename}")
            raise e
        return list()

    @classmethod
    def export(cls, mods: dict | list, language: str | None = None) -> None:
        assert mods, "Mods not loaded"

        filename = cls.get_language_filename(language=language)
        with open(DB_PATH / filename, "w", encoding="utf-8") as f:
            json.dump(mods, f, indent=4, ensure_ascii=False)

    @classmethod
    def get_default_mods(cls) -> list[dict]:
        return cls.load(language="")

    @classmethod
    def get_mod_list(
        cls, language: str | None = None, default_mods: list[dict] | None = None
    ) -> ModList:
        if default_mods is None:
            default_mods = cls.get_default_mods()

        if not language:
            source_list = default_mods
        elif language in (LANGUAGE_DEFAULT, "en"):
            source_list = cls.get_combine_language(
                default_mods, language, merge_urls_extra=True, merge_notes_extra=True
            )
        else:
            source_list = cls.get_combine_language(
                default_mods, "en", exclude_fields=["team", "translation_state"]
            )
            source_list = cls.get_combine_language(
                source_list, language, merge_urls_extra=True, merge_notes_extra=True
            )

        return ModList(Mod(**mod) for mod in source_list)

    @classmethod
    def get_combine_language(
        cls,
        source_list: list[dict],
        language_target: str,
        *,
        exclude_fields: None | list[str] = None,
        merge_urls_extra: bool = False,
        merge_notes_extra: bool = False,
    ) -> list[dict]:
        target_list = cls.load(language_target)
        source_list_pks = {mod["id"]: mod for mod in source_list}
        for mod_dict in target_list:
            pk = mod_dict["id"]

            source_list_pks[pk] |= {
                k: v
                for k, v in mod_dict.items()
                if v and (exclude_fields is None or k not in exclude_fields)
            }
            if merge_urls_extra and "urls_extra" in source_list_pks[pk]:
                source_list_pks[pk]["urls"] += source_list_pks[pk]["urls_extra"]
            if merge_notes_extra and "notes_extra" in source_list_pks[pk]:
                source_list_pks[pk]["notes"] += source_list_pks[pk]["notes_extra"]
        return list(source_list_pks.values())


class CleanModMixin:
    def __init__(self, data: dict):
        self.data = data
        self.cleaned_data: dict = dict()

    def clean_all(self) -> None:
        for field in fields(Mod):
            attr = field.name
            try:
                cleaned_value = getattr(self, f"clean_{attr}")()
            except AttributeError:
                pass
            else:
                if cleaned_value is not None:
                    self.cleaned_data[attr] = cleaned_value


# https://baldurs-gate.de/: threads/topic_name.id → threads/id
baldur_de = re.compile(r"(/?threads/)[^./]+\.")

# https://gibberlings3.net/: topic/id-topic_name → topic/id-x
gib_net = re.compile(r"(/(forums/topic|files/file)/\w+-)[^/]+")

# https://shsforums.net/: topic/id-topic_name → topic/id-x / forum/id-forum_name → forum/id-x
shs_net = re.compile(r"(/(topic|forum)/\w+-)[^/]+")


def minify_url(url: str) -> str:
    # remove `www.`
    url = url.replace("://www.", "://")

    if (
        url.startswith(github_url_prefix)
        and "/raw/" not in url
        and "releases/download/" not in url
        and "/tree/" not in url
        or url.startswith("https://forums.beamdog.com/discussion/")
        and not url.startswith("https://forums.beamdog.com/discussion/comment/")
        and "#Comment_" not in url
    ):
        url = "/".join(url.split("/")[:5])

    if url.startswith("https://baldurs-gate.de/index.php?threads/"):
        url = baldur_de.sub(r"\1", url)
    elif url.startswith("https://gibberlings3.net/"):
        url = gib_net.sub(r"\1l", url)
    elif url.startswith("https://shsforums.net/"):
        url = shs_net.sub(r"\1l", url)
    elif url.startswith("https://trow.cc/board/index.php?"):
        url = url.replace("https://trow.cc/board/index.php?", "https://trow.cc/board/")
    elif url.startswith("https://forums.blackwyrmlair.net/index.php?"):
        url = url.replace(
            "https://forums.blackwyrmlair.net/index.php?", "https://forums.blackwyrmlair.net?"
        )

    return url.removesuffix("/")


with open(DB_PATH / "author_pseudos.json", "r", encoding="utf-8") as f:
    author_pseudos = json.load(f)

AUTHOR_PSEUDOS: dict[str, tuple[str]] = {
    pseudo: k for k, pseudos in author_pseudos.items() for pseudo in pseudos if k != pseudo
}


def get_languages() -> list[str]:
    # auto-discover languages
    with os.scandir(DB_PATH) as it:
        return sorted(
            f.name.removeprefix("mods_").removesuffix(".json")
            for f in it
            if f.is_file() and f.name.endswith(".json") and f.name.startswith("mods_")
        )
