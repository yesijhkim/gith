const $ = (i) => document.getElementById(i);
async function post(u, b) {
  let r;
  try {
    r = await fetch(u, { method: "POST", headers: { "Content-Type": "application/json", "X-App": "1" }, body: JSON.stringify(b || {}) });
  } catch (e) {
    return { error: "가계부 프로그램에 연결할 수 없습니다. 프로그램이 꺼졌을 수 있습니다 — 바탕화면 '개인 가계부'를 다시 눌러 주세요." };
  }
  try { return await r.json(); } catch (e) { return { error: `프로그램 응답을 읽지 못했습니다 (코드 ${r.status}). 화면을 새로 고쳐 주세요.` }; }
}
function showError(msg) {
  $("e").textContent = msg;
  $("e").scrollIntoView({ block: "center", behavior: "smooth" });
  alert(msg);
}

async function begin() {
  const j = await post("/api/setup/begin");
  if (j.error) {
    if (j.error.includes("이미 설정")) { location.href = "/login"; return; }
    $("e").textContent = j.error; return;
  }
  $("qr").innerHTML = j.qr || "<div class='small'>(QR 그림을 만들 수 없습니다 — 설정 키를 직접 넣어 주세요)</div>";
  $("sec").textContent = j.secret.replace(/(.{4})/g, "$1 ").trim();
}
$("pick").addEventListener("click", async () => {
  $("pick").disabled = true;
  $("busy").textContent = "폴더 고르기 창을 열었습니다. 작업 표시줄에서 창을 찾아 폴더를 고르세요.";
  const j = await post("/api/pick_folder");
  $("pick").disabled = false; $("busy").textContent = "";
  if (j.folder) $("folder").value = j.folder;
  else if (j.error) showError(j.error);
});
$("f").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const v = (id) => $(id).value;
  if (v("pw").length < 8) return showError("비밀번호는 8자 이상으로 해 주세요.");
  if (v("pw") !== v("pw2")) return showError("비밀번호와 비밀번호 확인이 다릅니다.");
  if (v("code").replace(/\D/g, "").length !== 6) return showError("맨 아래 칸에 OTP 앱의 6자리 숫자를 넣어 주세요.");
  $("e").textContent = ""; $("go").disabled = true; $("go").textContent = "설정하는 중…";
  const j = await post("/api/setup/finish", { password: v("pw"), password2: v("pw2"), code: v("code"),
    folder: v("folder"), owner: v("owner"), salary: v("salary") });
  $("go").disabled = false; $("go").textContent = "설정 마치기";
  if (j.ok) {
    alert("설정을 마쳤습니다." + (j.output ? `\n엑셀 저장 위치: ${j.output}` : "\n저장 폴더는 [설정]에서 정해 주세요.") +
          "\n\n다음부터는 비밀번호와 OTP 숫자로 로그인합니다.");
    location.href = j.logged_in ? "/" : "/login";
    return;
  }
  const err = j.error || "설정하지 못했습니다";
  if (err.includes("이미 설정")) { alert("이미 설정되어 있습니다. 로그인 화면으로 갑니다."); location.href = "/login"; return; }
  $("code").value = "";
  showError(err);
  if (err.includes("시간이 지났")) begin();
});
begin();
