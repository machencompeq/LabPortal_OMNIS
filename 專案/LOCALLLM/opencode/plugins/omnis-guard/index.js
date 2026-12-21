import { readFileSync } from "node:fs"

// OMNIS 守門外掛。設定檔的 policies 只擋得到 read 與 edit 工具，
// 這裡補上三件事：
//   1. 指令（shell）或搜尋碰到機密檔時也擋下來，例如 `cat .env`、`type _private\key.txt`。
//   2. 使用者不小心貼了金鑰，送出前先遮掉。
//   3. 選「自動」時，依 models.json 的規則挑模型。
// 注意：指令內容用文字比對，擋得住不小心，擋不住刻意繞過。

const SECRET = [/(^|[\s"'`=\\/:])\.env(?!\.example)(\.[\w-]+)?(?=$|[\s"'`;|&)<>])/i, /(^|[\s"'`=\\/])_private([\\/\s"'`]|$)/i, /金鑰/]
const KEY = [/\bsk-[A-Za-z0-9_-]{16,}\b/g, /\bgh[pousr]_[A-Za-z0-9]{20,}\b/g, /\b(Bearer\s+)[A-Za-z0-9._-]{20,}/g, /\bomnis_[A-Za-z0-9_-]{16,}\b/g]

export const touchesSecret = (text) => SECRET.some((r) => r.test(String(text)))
export const maskKeys = (text) => KEY.reduce((t, r) => t.replace(r, "［已遮蔽的金鑰］"), String(text))

const load = () => {
  try {
    return JSON.parse(readFileSync(new URL("./models.json", import.meta.url), "utf8"))
  } catch {
    return { routes: [], fallback: "huihui_ai/gpt-oss-abliterated:20b" }
  }
}

// 只看使用者最後一句話與有沒有圖片；回傳 OpenCode 設定裡的模型代號
export const pick = (rules, text, image) => {
  const low = String(text).toLowerCase()
  const hit = rules.routes.find(({ when }) => {
    if (when.image) return image
    if (when.keywords) return when.keywords.some((k) => low.includes(k.toLowerCase()))
    return true
  })
  if (!hit) return rules.fallback
  return hit.think ? `${hit.model}-think` : hit.model
}

const hasImage = (node) => {
  if (Array.isArray(node)) return node.some(hasImage)
  if (!node || typeof node !== "object") return false
  const mime = node.mime ?? node.mediaType ?? node.mimeType
  if (typeof mime === "string" && mime.startsWith("image/")) return true
  return Object.values(node).some(hasImage)
}

export default {
  id: "omnis.guard",
  async setup(ctx) {
    await ctx.permission.hook("evaluate", (event) => {
      if (event.action === "skill" || event.action === "subagent") return
      if (event.resources.some(touchesSecret)) {
        event.effect = "deny"
        event.message = "OMNIS 規則：不能碰 .env、_private 或金鑰檔。"
      }
    })
    const rules = load()
    await ctx.session.hook("experimental.model.resolve", async (event) => {
      if (event.model.id !== "auto") return
      let messages = []
      try {
        messages = await ctx.session.context({ sessionID: event.sessionID })
      } catch {}
      const users = messages.filter((m) => m.type === "user" || m.role === "user")
      const last = users.at(-1)
      event.model = { providerID: event.model.providerID, id: pick(rules, last?.text ?? JSON.stringify(last ?? ""), hasImage(users)) }
    })
    await ctx.session.hook("prompt", (event) => {
      const masked = maskKeys(event.prompt.text)
      if (masked !== event.prompt.text) event.prompt.text = masked
    })
  },
}
