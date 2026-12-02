// Digest of every R1CS file in a folder as read by the r1csfile package (independent parser).
// Usage: npm i --no-save --prefix analysis r1csfile@0.0.48 && node analysis/r1cs_digest.mjs <dir>
import { readR1cs } from "r1csfile";
import { createHash } from "crypto";
import fs from "fs";

const dir = process.argv[2];
for (const f of fs.readdirSync(dir).sort()) {
  const r = await readR1cs(dir + "/" + f, { loadConstraints: true, loadMap: false, singleThread: true });
  const h = createHash("sha256");
  h.update([r.prime, r.nVars, r.nOutputs, r.nPubInputs, r.nPrvInputs, r.nConstraints].join(",") + "\n");
  for (const c of r.constraints) {
    const lcs = c.map(lc => Object.keys(lc).map(Number).sort((a, b) => a - b)
      .map(w => w + ":" + r.curve.Fr.toObject(lc[w]).toString()).join(" "));
    h.update(lcs.join("|") + "\n");
  }
  console.log(f, h.digest("hex"), r.nConstraints);
}
process.exit(0);
