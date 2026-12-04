"""Build the renderer web_bundle_path ZIP dynamically from this installation's embedded UI assets."""
import hashlib
import io
import os
from pathlib import Path
import struct
import tempfile
import zipfile

ANCHOR = b"m=Y.isModelSelectorOpen;var U=Y.setIsModelSelectorOpen;Y=pkc();"
EFFORT_ANCHOR = b"if(f=fV(a,c)){let k=eV(a,c)??f.base;"
HELPER_ANCHOR = b"function eLc(a,b,c=dLc(a?.trajectorySlice?.generatorMetadatasInSlice),d=!1)"
RESOLVE_ANCHOR = b"a=b?.find(k=>{var l=k.modelOrAlias;return l?g!==void 0?"
LABEL_ANCHOR = b"F.createElement(iDd,{placement:a,selectedModel:k,setSelectedModel:W"
SEND_ANCHOR = b"za=tp(Pa,oa.cascadeId);m&&E&&!Sa&&Ma===oa.cascadeId"
PICK_ANCHOR = b"customLabel:wa.isCustom?wa.label:void 0,contextWindow:ra,pick:"
HELPERS = """
function agResumeSlug(value){
  if(typeof value!=="string")return;
  const legacy=/^ag-codex-([1-9][0-9]{0,2})-([a-z0-9._-]+)$/.exec(value);
  if(legacy){
    const rest=legacy[2],n=Number(legacy[1]);
    if(n<=120&&rest[n]==="-"&&/^[a-z0-9][a-z0-9._-]*$/.test(rest.slice(0,n))&&/^[a-z0-9][a-z0-9_-]*$/.test(rest.slice(n+1)))
      return "codex-"+rest.slice(0,n)+"-"+rest.slice(n+1);
    return;
  }
  const match=/^codex-([a-z0-9][a-z0-9._-]*)$/.exec(value);
  if(match&&match[1].length<=151&&match[1].includes("-"))return value;
}
function agResumeMetadata(agent){
  return dLc(agent?.trajectorySlice?.generatorMetadatasInSlice)?.plannerConfig;
}
function agResumeExpected(metadata,state,cid){
  if(!cid)return;
  const selection=state.modelSelection,chosen=selection?.byConversation?.[cid];
  if(selection?.trajectorySync?.[cid]?.pick)return agResumeSlug(chosen?.customLabel);
  return agResumeSlug(metadata?.modelName);
}
function agResumeGuard(agent,state,cid,choice,config){
  const slice=agent?.trajectorySlice,latest=dLc(slice?.generatorMetadatasInSlice);
  if(!state.modelSelection?.trajectorySync?.[cid]?.pick&&tp(state,cid)?.stepCount>1&&
     !latest&&(!slice?.totalStepsLength||slice.totalGeneratorMetadataLength>0))
    throw Error("会话历史仍在加载。可在载入后重试，输入内容已保留。");
  const expected=agResumeExpected(latest?.plannerConfig,state,cid);
  if(!expected)return;
  const option=GD(state).find(row=>row.modelId===expected&&!row.disabled);
  if(!option||choice?.modelId!==expected||config?.plannerConfig?.planModel!==option.value)
    throw Error("已选订阅模型尚不可用，输入内容已保留。请等待模型恢复，或在模型菜单中明确另选模型。");
}
""".encode()
# Ilc builds the effortGroup model passed to XCd. Only reorder our own namespace,
# keeping the host's original byEffort map and selected enum.
EFFORT_HOOK = b"""
const family=eV(a,c);
if(typeof family==="string"&&/^codex-[a-z0-9][a-z0-9._-]*$/.test(family)&&a.modelId?.startsWith(family+"-")){
  const order=["none","minimal",...Nkc],visible=f.efforts.filter(effort=>effort.toLowerCase()!=="ultra");
  f={...f,efforts:[...order.filter(effort=>visible.includes(effort)),...visible.filter(effort=>!order.includes(effort))]};
}
"""
# mDd is the original native model button. S is its existing Redux store.
# nkc updates model state through the native service and default filtering.
HOOK = """
const catalogService=(0,F.useContext)(fC),catalogGeminiOnly=Kk().get("models")?.geminiModelsOnly===true;
const catalogMetadata=dm(n,{selector:agResumeMetadata});
const catalogExpected=cm(state=>B?void 0:agResumeExpected(catalogMetadata,state,b));
const catalogMissing=!L&&catalogExpected&&k?.modelId!==catalogExpected?catalogExpected:void 0;
const [catalogExpired,setCatalogExpired]=(0,F.useState)(false);
const catalogButton=catalogMissing?{label:catalogExpired?"已选订阅模型暂不可用":"正在恢复订阅模型"}:k;
(0,F.useEffect)(()=>{
  setCatalogExpired(false);
  if((!m&&!catalogMissing)||!catalogService)return;
  const auth=Xl(S.getState());
  if(auth?.state==="signedOut")return;
  let disposed=false,sequence=0;
  const refresh=()=>{
    if(disposed||Xl(S.getState())!==auth)return;
    const request=++sequence;
    void nkc({agentService:catalogService,store:S,geminiModelsOnly:catalogGeminiOnly,
      isDisposed:()=>disposed||request!==sequence||Xl(S.getState())!==auth,ifFetchFails:"keepStatus"});
  };
  refresh();
  const timers=(catalogMissing?[400,1200,2500,5000,10000,20000]:[2500]).map(delay=>setTimeout(refresh,delay));
  if(catalogMissing)timers.push(setTimeout(()=>{if(!disposed)setCatalogExpired(true)},24000));
  return ()=>{disposed=true;timers.forEach(clearTimeout)};
},[m,b,catalogMissing,catalogService,catalogGeminiOnly,S]);
""".encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def original_bundle(language_server):
    data = Path(language_server).read_bytes()
    pos = len(data)
    found = []
    while True:
        idx = data.rfind(b"PK\x05\x06", 0, pos)
        if idx < 0:
            break
        pos = idx
        if idx + 22 > len(data):
            continue
        disk, cd_disk, _, entries_tot, cd_size, cd_off, com_len = struct.unpack("<HHHHIIH", data[idx + 4 : idx + 22])
        if disk != 0 or cd_disk != 0 or entries_tot < 1 or cd_size < 64 or idx + 22 + com_len > len(data):
            continue
        zip_start = idx - cd_size - cd_off
        zip_end = idx + 22 + com_len
        if zip_start < 0 or data[zip_start : zip_start + 4] != b"PK\x03\x04":
            continue
        chunk = data[zip_start:zip_end]
        try:
            with zipfile.ZipFile(io.BytesIO(chunk)) as zf:
                if "main.js" in zf.namelist():
                    found.append(chunk)
                    if len(found) > 1:
                        break
        except zipfile.BadZipFile:
            continue
    require(len(found) == 1, "Could not locate embedded web bundle in language_server.exe")
    return found[0]


def overlay_edits():
    return [
        (HELPER_ANCHOR, HELPERS + HELPER_ANCHOR),
        (RESOLVE_ANCHOR, b"a=agResumeSlug(f)?b?.find(k=>k.modelId===f&&!k.disabled):" + RESOLVE_ANCHOR[2:]),
        (ANCHOR, ANCHOR + HOOK),
        (EFFORT_ANCHOR, b"if(f=fV(a,c)){" + EFFORT_HOOK + b"let k=eV(a,c)??f.base;"),
        (LABEL_ANCHOR, LABEL_ANCHOR.replace(b"selectedModel:k", b"selectedModel:catalogButton")),
        (PICK_ANCHOR, PICK_ANCHOR.replace(b":void 0,", b":agResumeSlug(wa.modelId),")),
        (SEND_ANCHOR, SEND_ANCHOR.replace(b";m&&", b";if(b===oa.cascadeId&&!c&&!k&&!Sa)agResumeGuard(z(b)?.getState(),Pa,b,q,oa.cascadeConfig);m&&")),
    ]


def edit_main(data):
    edits = overlay_edits()
    require(b"function agResumeSlug(" not in data, "Embedded web bundle is already patched")
    require(all(data.count(a) == 1 for a, _ in edits), "Unexpected native model picker or send path for this Antigravity version")
    for anchor, replacement in edits:
        data = data.replace(anchor, replacement)
    return data


def write_overlay(source, target):
    # ZIP_STORED and normalized headers give identical output across Python/zlib versions.
    with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(target, "w") as output:
        names = original.namelist()
        require("main.js" in names and len(names) == len(set(names)), "Unexpected bundle members")
        for item in original.infolist():
            data = original.read(item)
            new = zipfile.ZipInfo(item.filename, date_time=(1980, 1, 1, 0, 0, 0))
            new.create_system = 0
            new.external_attr = 16 if item.is_dir() else 32
            output.writestr(new, edit_main(data) if item.filename == "main.js" else data)


def ensure_overlay(language_server: Path, target_dir: Path) -> str:
    source = original_bundle(language_server)
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target_dir, suffix=".tmp")
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            write_overlay(source, stream)
            stream.flush()
            os.fsync(stream.fileno())
        actual = file_digest(temp)
        target_zip = target_dir / (actual + ".zip")
        if target_zip.exists():
            require(file_digest(target_zip) == actual, "Existing UI overlay has unexpected contents")
            return actual
        try:
            os.link(temp, target_zip)
        except FileExistsError:
            require(file_digest(target_zip) == actual, "Concurrent overlay change")
        return actual
    finally:
        temp.unlink(missing_ok=True)
