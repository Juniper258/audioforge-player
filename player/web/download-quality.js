window.downloadQualityForm = (_t, c) => `<form class="dlcard set" id="dlQualityForm"><b>${_t("Download options")}</b>
    <label>${_t("Quality with a connected account")}<select name="quality">
      <option value="HI_RES_LOSSLESS"${c.quality === "LOSSLESS" ? "" : " selected"}>${_t("FLAC Hi-Res up to 24-bit / 192 kHz")}</option>
      <option value="LOSSLESS"${c.quality === "LOSSLESS" ? " selected" : ""}>FLAC 16-bit / 44.1 kHz (CD)</option></select></label>
    <label>${_t("Standard quality")}<select name="normal_quality"><option value="FLAC">FLAC (CD)</option>
      <option value="MP3_320"${c.normal_quality === "MP3_320" ? " selected" : ""}>MP3 320 kbps</option><option value="AAC_256"${c.normal_quality === "AAC_256" ? " selected" : ""}>AAC 256 kbps</option>
      <option value="MP3_128"${c.normal_quality === "MP3_128" ? " selected" : ""}>MP3 128 kbps</option></select></label>
    <label>${_t("Fallback audio format")}<select name="youtube_format">
      <option value="disabled"${c.youtube_format === "disabled" ? " selected" : ""}>${_t("Skip the web audio fallback")}</option>
      <option value="original"${!["disabled", "mp3", "m4a", "opus"].includes(c.youtube_format) ? " selected" : ""}>${_t("Original audio, usually Opus (least quality loss)")}</option>
      <option value="mp3"${c.youtube_format === "mp3" ? " selected" : ""}>${_t("MP3 (wider compatibility)")}</option>
      <option value="m4a"${c.youtube_format === "m4a" ? " selected" : ""}>AAC (.m4a)</option>
      <option value="opus"${c.youtube_format === "opus" ? " selected" : ""}>Opus (.opus)</option></select></label>
    <button class="btn" type="submit">${_t("Save")}</button></form>`;
