/* Liaison USB entre une page du site et une luciole branchée.
 *
 * Deux chemins vers la luciole, derrière la même interface :
 *  - Web Serial (Chrome et Edge sur ordinateur) ;
 *  - WebUSB avec une couche CDC-ACM écrite ici (Chrome sur Android, dont le
 *    Web Serial existe mais ne sait pas ouvrir un appareil USB).
 *
 *   const lien = await connecter({ choisir, ligne, fin });
 *   lien.envoyer('status');
 *   lien.fermer();
 *
 * ligne(texte) est appelée pour chaque ligne reçue. fin(erreur) est appelée
 * une fois, quand la liaison tombe sans qu'on l'ait fermée (câble débranché).
 * connecter() échoue avec l'erreur du navigateur : NotFoundError si la
 * personne a refermé la liste sans choisir.
 */
const ESPRESSIF = 0x303a;
const android = /Android/i.test(navigator.userAgent);
const parSerie = !android && 'serial' in navigator;
const parUsb = !parSerie && 'usb' in navigator;

/* Faux si ce navigateur ne donne accès à aucun port USB (Firefox, Safari, iPhone). */
export const usbDisponible = parSerie || parUsb;

function portSerie(port) {
  let lecteur = null, ecrivain = null;
  return {
    async ouvrir() { await port.open({ baudRate: 115200 }); ecrivain = port.writable.getWriter(); lecteur = port.readable.getReader(); },
    async ecrire(octets) { await ecrivain.write(octets); },
    async lire() { const { value, done } = await lecteur.read(); return done ? null : value; },
    async fermer() {
      try { lecteur && await lecteur.cancel(); } catch (e) {}
      try { lecteur && lecteur.releaseLock(); } catch (e) {}
      try { ecrivain && ecrivain.releaseLock(); } catch (e) {}
      try { await port.close(); } catch (e) {}
    },
  };
}

function portUsb(appareil) {
  let entree = null, sortie = null;
  return {
    async ouvrir() {
      await appareil.open();
      if (!appareil.configuration) await appareil.selectConfiguration(1);
      let controle = null, donnees = null;
      for (const itf of appareil.configuration.interfaces) {
        const alt = itf.alternates[0];
        if (alt.interfaceClass === 2 && !controle) controle = itf;
        if (alt.interfaceClass === 10 && !donnees) {
          donnees = itf;
          for (const ep of alt.endpoints) if (ep.type === 'bulk') { if (ep.direction === 'in') entree = ep.endpointNumber; else sortie = ep.endpointNumber; }
        }
      }
      if (!donnees || entree == null || sortie == null) throw new Error('interface série introuvable sur cet appareil');
      /* L'interface de contrôle est facultative : sans elle, les données passent quand même. */
      if (controle) { try { await appareil.claimInterface(controle.interfaceNumber); } catch (e) { controle = null; } }
      await appareil.claimInterface(donnees.interfaceNumber);
      if (controle) {
        const cible = { requestType: 'class', recipient: 'interface', index: controle.interfaceNumber };
        try { await appareil.controlTransferOut({ ...cible, request: 0x20, value: 0 }, new Uint8Array([0x00, 0xc2, 0x01, 0x00, 0, 0, 8])); } catch (e) {}   /* 115200 bauds, 8N1 */
        try { await appareil.controlTransferOut({ ...cible, request: 0x22, value: 0x03 }); } catch (e) {}                                                /* DTR et RTS */
      }
    },
    async ecrire(octets) { const r = await appareil.transferOut(sortie, octets); if (r.status !== 'ok') throw new Error('écriture USB : ' + r.status); },
    async lire() {
      const r = await appareil.transferIn(entree, 512);
      if (r.status === 'stall') { await appareil.clearHalt('in', entree); return new Uint8Array(0); }
      if (r.status !== 'ok') throw new Error('lecture USB : ' + r.status);
      return new Uint8Array(r.data.buffer, r.data.byteOffset, r.data.byteLength);
    },
    async fermer() { try { await appareil.close(); } catch (e) {} },
  };
}

/* Une seule luciole déjà autorisée et branchée : on la prend sans rien
 * demander. Sinon, ou si choisir est vrai, le navigateur affiche sa liste. */
async function choisirPort(choisir) {
  if (parSerie) {
    const connus = (await navigator.serial.getPorts()).filter(p => { try { return p.getInfo().usbVendorId === ESPRESSIF; } catch (e) { return false; } });
    return portSerie(!choisir && connus.length === 1 ? connus[0] : await navigator.serial.requestPort({ filters: [{ usbVendorId: ESPRESSIF }] }));
  }
  if (parUsb) {
    const connus = (await navigator.usb.getDevices()).filter(d => d.vendorId === ESPRESSIF);
    return portUsb(!choisir && connus.length === 1 ? connus[0] : await navigator.usb.requestDevice({ filters: [{ vendorId: ESPRESSIF }] }));
  }
  throw new Error('ce navigateur ne donne pas accès aux ports USB');
}

export async function connecter({ choisir = false, ligne, fin }) {
  const port = await choisirPort(choisir);
  try { await port.ouvrir(); } catch (e) { await port.fermer(); throw e; }
  let ouvert = true;
  const enc = new TextEncoder(), dec = new TextDecoder();

  (async () => {
    let tampon = '', erreur = null;
    try {
      while (ouvert) {
        const octets = await port.lire();
        if (octets === null) break;
        tampon += dec.decode(octets, { stream: true });
        let i;
        while ((i = tampon.indexOf('\n')) >= 0) {
          const texte = tampon.slice(0, i).replace(/\r$/, '');
          tampon = tampon.slice(i + 1);
          /* Une erreur de la page sur une ligne ne doit pas couper la liaison. */
          try { ligne(texte); } catch (e) { console.error('ligne reçue :', texte, e); }
        }
        if (tampon.length > 65536) tampon = '';     /* jamais de fin de ligne : ce n'est pas une luciole */
      }
    } catch (e) { erreur = e; }
    if (!ouvert) return;
    ouvert = false;
    await port.fermer();
    fin(erreur);
  })();

  return {
    /* Vrai si la commande est partie. */
    async envoyer(commande) {
      if (!ouvert) return false;
      try { await port.ecrire(enc.encode(commande + '\n')); return true; } catch (e) { return false; }
    },
    async fermer() {
      if (!ouvert) return;
      ouvert = false;
      await port.fermer();
    },
  };
}
