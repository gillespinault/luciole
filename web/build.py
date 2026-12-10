#!/usr/bin/env python3
"""Assemble le dossier web/firmware/ pour la page d'installation (ESP Web Tools).

  python3 web/build.py --local    # prend les binaires de firmware/build
  python3 web/build.py            # suppose les binaires déjà copiés dans web/firmware/esp32c6/ (CI)

Produit : web/simulation/index.html (copie de sim/index.html),
          web/firmware/manifest.json (ce que la page installe),
          web/firmware/index.json (version et contrat radio, pour les pages).

Le manifeste n'écrit pas la partition des réglages (NVS) : une mise à jour garde
le nombre de LED, le nom et la luminosité de la luciole. Le nombre de LED se
règle depuis la page web/luciole/.
"""
import argparse, json, os, re, shutil, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web", "firmware")
HDR = os.path.join(ROOT, "firmware", "main", "luciole.h")

CIBLE, FAMILLE, BUILD = "esp32c6", "ESP32-C6", "build"    # cible IDF, famille de puce ESP Web Tools, dossier de build local
BOOTLOADER_OFFSET = 0x0   # ESP32-C6 : 0x0 (l'ESP32 classique serait 0x1000)
TABLE_OFFSET = 0x8000
APP_OFFSET = 0x10000


def header_value(name, pattern):
    src = open(HDR, encoding="utf-8").read()
    m = re.search(r"#define\s+%s\s+%s" % (name, pattern), src)
    if not m:
        sys.exit("%s introuvable dans luciole.h" % name)
    return m.group(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", action="store_true", help="copier les binaires depuis firmware/build")
    a = ap.parse_args()

    version = header_value("L2_FW_VERSION", r'"([^"]+)"')
    protocol = int(header_value("L2_PROTO_VERSION", r"(\d+)"))
    dst = os.path.join(WEB, CIBLE)

    if a.local:
        src = os.path.join(ROOT, "firmware", BUILD)
        os.makedirs(dst, exist_ok=True)
        shutil.copy(os.path.join(src, "bootloader", "bootloader.bin"), dst)
        shutil.copy(os.path.join(src, "partition_table", "partition-table.bin"), dst)
        shutil.copy(os.path.join(src, "luciole.bin"), dst)

    sim_dst = os.path.join(ROOT, "web", "simulation"); os.makedirs(sim_dst, exist_ok=True)
    shutil.copy(os.path.join(ROOT, "sim", "index.html"), os.path.join(sim_dst, "index.html"))

    if not os.path.exists(os.path.join(dst, "luciole.bin")):
        sys.exit("aucun binaire dans %s" % dst)
    manifest = {
        "name": "Luciole²", "version": version, "new_install_prompt_erase": True,
        "builds": [{
            "chipFamily": FAMILLE,
            "parts": [
                {"path": "%s/bootloader.bin" % CIBLE, "offset": BOOTLOADER_OFFSET},
                {"path": "%s/partition-table.bin" % CIBLE, "offset": TABLE_OFFSET},
                {"path": "%s/luciole.bin" % CIBLE, "offset": APP_OFFSET},
            ]}],
    }
    json.dump(manifest, open(os.path.join(WEB, "manifest.json"), "w"), ensure_ascii=False, indent=1)
    json.dump({"version": version, "protocol": protocol}, open(os.path.join(WEB, "index.json"), "w"), ensure_ascii=False, indent=1)
    print("web/firmware : fw %s, protocole %d, %s" % (version, protocol, FAMILLE))


if __name__ == "__main__":
    main()
