const $ = (i) => document.getElementById(i);
const post = (u, b) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json", "X-App": "1" }, body: JSON.stringify(b || {}) }).then((r) => r.json());

async function begin() {
  const j = await post("/api/setup/begin");
  if (j.error) { $("e").textContent = j.error; return; }
  $("qr").innerHTML = j.qr || "<div class='small'>(QR 그림을 만들 수 없습니다 — 설정 키를 직접 넣어 주세요)</div>";
  $("sec").textContent = j.secret.replace(/(.{4})/g, "$1 ").trim();
}
$("pick").addEventListener("click", async () => {
  const j = await post("/api/pick_folder");
  if (j.folder) $("folder").value = j.folder;
  else if (j.error) $("e").textContent = j.error;
});
$("f").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("e").textContent = ""; $("go").disabled = true;
  const j = await post("/api/setup/finish", { password: $("pw").value, password2: $("pw2").value, code: $("code").value,
    folder: $("folder").value, owner: $("owner").value, salary: $("salary").value });
  $("go").disabled = false;
  if (j.ok) { alert("설정했습니다. 이제 비밀번호와 OTP로 로그인하세요. (OTP 숫자는 30초마다 바뀝니다)"); location.href = "/login"; return; }
  $("e").textContent = j.error || "설정하지 못했습니다";
  if ((j.error || "").includes("시간이 지났")) begin();
});
begin();
