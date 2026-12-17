"""Extract short adjacent verb-object combinations, not sentences, from 8 Sidor."""

import argparse
import bz2
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from ordbok import resources


ARCHIVE_HASH = "19cdedbc28a754d9aa996fd3ccfd3ace4c40b0cc19f9791e291f3d730d6e2a01"
# Dependency labels alone don't distinguish inversion ("säger regeringen")
# from real objects. Only publish selected combinations attested by the corpus.
SELECTED = set("""adoptera barn|anmäla brottet|anställa folk|använda internet|använda pengarna|avbryta matchen
avgöra matchen|avgöra saken|avslöja fusket|avslöja hemligheter|baka bullar|begära hjälp|behålla makten
behålla jobbet|behöva hjälp|behöva vård|behöva stöd|berätta sanningen|betala skatt|betala böter|bilda regering
boka tid|boka biljetter|borsta tänderna|bota sjukdomar|bygga hus|bygga bostäder|byta namn|byta jobb
erkänna brottet|fira jul|flytta pengar|fortsätta arbetet|fälla träd|färga håret|få hjälp|få jobb|föda barn
följa reglerna|följa lagen|följa råden|förlora pengar|förlora jobbet|förlora matchen|förstå problemet
ge stöd|ge order|godkänna avtalet|grilla korv|göra mål|ha problem|ha makten|hitta jobb|hitta spår
hämta mat|hålla avstånd|hålla koll|höja skatten|höja lönerna|jämföra siffror|kosta pengar|köra bil
leda arbetet|lämna landet|läsa nyheter|läsa böcker|låna pengar|låna böcker|lösa problemet|lösa krisen
mata fåglar|mena allvar|minska utsläppen|minska risken|missa chansen|mäta temperaturen|måla tavlor|nå målet
odla mat|panta flaskor|plantera träd|plocka bär|plocka svamp|prata svenska|prata politik|påverka valet
rädda liv|räkna rösterna|satsa pengar|se filmen|sjunga opera|skapa jobb|skapa problem|skicka pengar
skriva boken|skriva böcker|skänka pengar|skärpa reglerna|sköta jobbet|släcka elden|slå rekord|slå världsrekord
sprida lögner|ställa frågor|ställa krav|stödja förslaget|sy kläder|sänka räntan|sänka skatten|sätta betyg
sätta fart|söka jobb|söka tillstånd|ta makten|ta medalj|tala svenska|tanka bilen|tappa balansen|tappa kontrollen
tjäna pengar|toppa listan|tända ljus|undersöka saken|veta sanningen|vinna matchen|vinna valet|vinna guld
välja skola|ändra reglerna|ändra lagen|åka skidor|åka tåg|överklaga domen""".replace("\n", "|").split("|"))


def extract(path: Path) -> dict:
    resources.verify(path, ARCHIVE_HASH)
    articles = Counter()
    pairs = set()
    with bz2.open(path) as stream:
        for _, node in ET.iterparse(stream):
            if node.tag == "sentence":
                for verb, obj in zip(node, node[1:]):
                    if (verb.get("pos") != "VB" or obj.get("pos") != "NN"
                            or obj.get("deprel") != "OO" or obj.get("dephead") != verb.get("ref")
                            or not verb.get("msd", "").endswith(".AKT")):
                        continue
                    key = verb.get("lex", "").strip("|")
                    if re.fullmatch(r"[a-zåäöé]+[.][.]vb[.]\d+", key) and re.fullmatch(r"[a-zåäöé]+", obj.text or ""):
                        pairs.add((key, obj.text))
                node.clear()
            elif node.tag == "text":
                articles.update(pairs)
                pairs.clear()
                node.clear()
    groups = defaultdict(list)
    for (key, noun), count in sorted(articles.items(), key=lambda pair: (-pair[1], pair[0])):
        phrase = key.partition("..")[0] + " " + noun
        if count >= 5 and phrase in SELECTED and len(groups[key]) < 3:
            groups[key].append({"phrase": phrase, "articles": count})
    return {"source": "https://doi.org/10.23695/f6ds-f045", "license": "CC-BY-4.0",
            "sha256": ARCHIVE_HASH, "by_lemgram": dict(groups)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(extract(args.source), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
