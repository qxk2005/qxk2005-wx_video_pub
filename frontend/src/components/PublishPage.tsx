import { useEffect, useState } from 'react'
import { Film, Image as ImageIcon, MapPin, Music, Send, Save, Upload, X, Search, Sparkles } from 'lucide-react'
import { api } from '../api'
import type { Account, BgmItem } from '../types'

const DEFAULT_DECLARATION_TAGS = [
  { tag_type: 1, tag_name: '含AI生成内容' },
  { tag_type: 0, tag_name: '无需标注' },
  { tag_type: 3, tag_name: '内容为虚构剧情，仅供娱乐' },
  { tag_type: 8, tag_name: '个人观点，仅供参考' },
  { tag_type: 2, tag_name: '内容包含营销广告' },
  { tag_type: 5, tag_name: '内容为自行拍摄' },
  { tag_type: 7, tag_name: '内容为转载' },
]

interface Props {
  accounts: Account[]
  selectedAccountId: string
  onNotify: (msg: string, type?: 'success' | 'error') => void
  onGoTasks: () => void
  onGoDrafts: () => void
}

export function PublishPage({ accounts, selectedAccountId, onNotify, onGoTasks, onGoDrafts }: Props) {
  const [mediaType, setMediaType] = useState<'video' | 'images'>('video')
  const [videoPath, setVideoPath] = useState('')
  const [coverPath, setCoverPath] = useState('')
  const [imagePaths, setImagePaths] = useState<string[]>([])
  const [imageInput, setImageInput] = useState('')
  const [title, setTitle] = useState('')
  const [shortTitle, setShortTitle] = useState('')
  const [description, setDescription] = useState('')
  const [topicsText, setTopicsText] = useState('')
  const [location, setLocation] = useState('')
  const [schedule, setSchedule] = useState('')
  const [musicId, setMusicId] = useState('')
  const [waitClip, setWaitClip] = useState(true)
  // 内容声明（全局默认勾选 1=含AI生成内容）与原创声明
  const [declarationTagType, setDeclarationTagType] = useState<number>(1)
  const [repostSource, setRepostSource] = useState('')
  const [original, setOriginal] = useState(false)
  const [originalType, setOriginalType] = useState<number>(3)
  const [declarationTags, setDeclarationTags] = useState(DEFAULT_DECLARATION_TAGS)
  const [originalCategories, setOriginalCategories] = useState<
    Array<{ original_type: number; display_name: string; support_media_types: number[] }>
  >([
    { original_type: 3, display_name: '知识', support_media_types: [2, 4] },
    { original_type: 24, display_name: '生活', support_media_types: [2, 4] },
  ])

  const [uploading, setUploading] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  // 辅助搜索：位置 & BGM
  const [locResults, setLocResults] = useState<Array<Record<string, any>>>([])
  const [bgmQuery, setBgmQuery] = useState('')
  const [bgmResults, setBgmResults] = useState<BgmItem[]>([])

  const accountId = selectedAccountId || accounts[0]?.id || ''

  useEffect(() => {
    if (!accountId) return
    api
      .getDeclarations(accountId)
      .then((res) => {
        if (res.content_declarations?.length) {
          setDeclarationTags(res.content_declarations)
        }
        if (res.original_categories?.length) {
          setOriginalCategories(res.original_categories)
        }
      })
      .catch(() => {})
  }, [accountId])

  const parseTopics = () =>
    topicsText
      .split(/[,，\s#]+/)
      .map((s) => s.trim())
      .filter(Boolean)

  const handleUpload = async (files: FileList | null, target: 'video' | 'cover' | 'images') => {
    if (!files || files.length === 0) return
    setUploading(true)
    try {
      if (target === 'images') {
        const uploaded: string[] = []
        for (const f of Array.from(files)) {
          const res = await api.uploadFile(f)
          uploaded.push(res.path)
        }
        setImagePaths((prev) => [...prev, ...uploaded].slice(0, 18))
        onNotify(`已上传 ${uploaded.length} 张图片`)
      } else {
        const res = await api.uploadFile(files[0])
        if (target === 'video') setVideoPath(res.path)
        if (target === 'cover') setCoverPath(res.path)
        onNotify(`上传成功：${res.original_name}`)
      }
    } catch (e: any) {
      onNotify(e.message || '上传失败', 'error')
    } finally {
      setUploading(false)
    }
  }

  const addImageUrl = () => {
    const val = imageInput.trim()
    if (!val) return
    setImagePaths((prev) => [...prev, val].slice(0, 18))
    setImageInput('')
  }

  const handleSearchLocation = async () => {
    if (!location.trim()) return
    try {
      const res = await api.searchLocations(location.trim(), accountId || undefined)
      setLocResults(res.items || [])
    } catch (e: any) {
      onNotify(e.message || '搜索位置失败', 'error')
    }
  }

  const handleSearchBgm = async () => {
    try {
      const res = await api.searchBgm(bgmQuery.trim(), accountId || undefined)
      setBgmResults(res.items || [])
    } catch (e: any) {
      onNotify(e.message || '搜索配乐失败', 'error')
    }
  }

  const handleSaveDraft = async () => {
    setSubmitting(true)
    try {
      await api.createDraft({
        account_id: accountId || null,
        media_type: mediaType,
        title: title.trim(),
        short_title: shortTitle.trim(),
        description,
        topics: parseTopics(),
        video_path: videoPath.trim() || null,
        cover_path: coverPath.trim() || null,
        image_paths: imagePaths,
        location: location.trim() || null,
        schedule: schedule.trim() || null,
        music_id: musicId.trim() || null,
        wait_clip: waitClip,
        ai_generated: declarationTagType === 1,
        declaration_tag_type: declarationTagType,
        repost_source: declarationTagType === 7 ? repostSource.trim() || null : null,
        original,
        original_type: original ? originalType : null,
        source: 'webui',
        status: 'draft',
      })
      onNotify('已保存到本地草稿箱')
      onGoDrafts()
    } catch (e: any) {
      onNotify(e.message || '保存草稿失败', 'error')
    } finally {
      setSubmitting(false)
    }
  }

  const handlePublish = async () => {
    if (!accountId) {
      onNotify('请先在“账号与 MCP”页面扫码登录或添加视频号账号', 'error')
      return
    }
    if (mediaType === 'video' && !videoPath.trim()) {
      onNotify('请先上传视频或填写视频路径 / URL', 'error')
      return
    }
    if (mediaType === 'images') {
      if (imagePaths.length === 0) {
        onNotify('请至少添加 1 张图片', 'error')
        return
      }
      if (!title.trim()) {
        onNotify('图文发布必须填写标题（≤22字）', 'error')
        return
      }
    }

    setSubmitting(true)
    try {
      if (mediaType === 'video') {
        await api.publishVideo({
          account_id: accountId,
          video_path: videoPath.trim(),
          description,
          short_title: shortTitle.trim(),
          topics: parseTopics(),
          cover_path: coverPath.trim() || null,
          location: location.trim() || null,
          schedule: schedule.trim() || null,
          wait_clip: waitClip,
          ai_generated: declarationTagType === 1,
          declaration_tag_type: declarationTagType,
          repost_source: declarationTagType === 7 ? repostSource.trim() || null : null,
          original,
          original_type: original ? originalType : null,
          source: 'webui',
        })
      } else {
        await api.publishImages({
          account_id: accountId,
          image_paths: imagePaths,
          title: title.trim(),
          description,
          topics: parseTopics(),
          location: location.trim() || null,
          schedule: schedule.trim() || null,
          music_id: musicId.trim() || null,
          ai_generated: declarationTagType === 1,
          declaration_tag_type: declarationTagType,
          repost_source: declarationTagType === 7 ? repostSource.trim() || null : null,
          original,
          original_type: original ? originalType : null,
          source: 'webui',
        })
      }
      onNotify('发布任务已提交，正在后台执行')
      onGoTasks()
    } catch (e: any) {
      onNotify(e.message || '提交发布失败', 'error')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="max-w-4xl space-y-6">
      {/* 模式切换 */}
      <div className="flex items-center gap-3">
        <button
          onClick={() => setMediaType('video')}
          className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium transition ${
            mediaType === 'video'
              ? 'bg-emerald-600 text-white shadow-sm'
              : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50'
          }`}
        >
          <Film className="h-4 w-4" />
          发布视频
        </button>
        <button
          onClick={() => setMediaType('images')}
          className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium transition ${
            mediaType === 'images'
              ? 'bg-emerald-600 text-white shadow-sm'
              : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50'
          }`}
        >
          <ImageIcon className="h-4 w-4" />
          发布图文
        </button>
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
        {mediaType === 'video' ? (
          <>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1.5">
                视频文件（支持上传、本地路径或 http(s) URL）
              </label>
              <div className="flex gap-2">
                <input
                  value={videoPath}
                  onChange={(e) => setVideoPath(e.target.value)}
                  placeholder="/path/to/video.mp4 或 https://..."
                  className="flex-1 rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                />
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">
                  <Upload className="h-4 w-4" />
                  {uploading ? '上传中...' : '上传视频'}
                  <input
                    type="file"
                    accept="video/mp4,video/*"
                    className="hidden"
                    disabled={uploading}
                    onChange={(e) => handleUpload(e.target.files, 'video')}
                  />
                </label>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1.5">
                  短标题（6–16 字，可选）
                </label>
                <input
                  value={shortTitle}
                  onChange={(e) => setShortTitle(e.target.value)}
                  maxLength={16}
                  placeholder="用于视频号短标题展示"
                  className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1.5">
                  自定义封面（可选，不填自动抽帧）
                </label>
                <div className="flex gap-2">
                  <input
                    value={coverPath}
                    onChange={(e) => setCoverPath(e.target.value)}
                    placeholder="本地图片路径或 URL"
                    className="flex-1 rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                  />
                  <label className="inline-flex cursor-pointer items-center gap-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 hover:bg-slate-100">
                    <Upload className="h-4 w-4" />
                    上传
                    <input
                      type="file"
                      accept="image/jpeg,image/png"
                      className="hidden"
                      disabled={uploading}
                      onChange={(e) => handleUpload(e.target.files, 'cover')}
                    />
                  </label>
                </div>
              </div>
            </div>
          </>
        ) : (
          <>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1.5">
                图文标题（必填，≤22 字）
              </label>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={22}
                placeholder="输入吸引人的图文标题"
                className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1.5">
                图片列表（最多 18 张，JPEG/PNG）
              </label>
              <div className="flex gap-2 mb-2">
                <input
                  value={imageInput}
                  onChange={(e) => setImageInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && addImageUrl()}
                  placeholder="输入本地图片路径或 URL 后回车添加"
                  className="flex-1 rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={addImageUrl}
                  className="rounded-xl border border-slate-200 px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  添加
                </button>
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">
                  <Upload className="h-4 w-4" />
                  上传图片
                  <input
                    type="file"
                    multiple
                    accept="image/jpeg,image/png"
                    className="hidden"
                    disabled={uploading}
                    onChange={(e) => handleUpload(e.target.files, 'images')}
                  />
                </label>
              </div>
              {imagePaths.length > 0 && (
                <div className="space-y-1.5">
                  {imagePaths.map((p, idx) => (
                    <div
                      key={`${p}-${idx}`}
                      className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-1.5 text-xs text-slate-700"
                    >
                      <span className="truncate">
                        {idx + 1}. {p}
                      </span>
                      <button
                        onClick={() => setImagePaths((prev) => prev.filter((_, i) => i !== idx))}
                        className="ml-2 text-slate-400 hover:text-rose-600"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}

        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1.5">
            正文描述（≤1000 字）
          </label>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={4}
            maxLength={1000}
            placeholder="输入视频或图文描述..."
            className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-sm font-medium text-slate-700 mb-1.5">
              话题标签（用空格或逗号分隔）
            </label>
            <input
              value={topicsText}
              onChange={(e) => setTopicsText(e.target.value)}
              placeholder="例如：日常 Vlog 科技分享"
              className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700 mb-1.5">
              定时发布（可选，留空立即发布）
            </label>
            <input
              value={schedule}
              onChange={(e) => setSchedule(e.target.value)}
              placeholder="例如：2026-12-20 18:00"
              className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            />
          </div>
        </div>

        {/* 位置搜索 */}
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1.5">
            位置关键词（可选）
          </label>
          <div className="flex gap-2">
            <div className="relative flex-1">
              <MapPin className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="例如：北京市 或 咖啡厅"
                className="w-full rounded-xl border border-slate-200 pl-9 pr-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={handleSearchLocation}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3.5 py-2 text-sm text-slate-700 hover:bg-slate-50"
            >
              <Search className="h-4 w-4" />
              查位置
            </button>
          </div>
          {locResults.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {locResults.slice(0, 8).map((item, i) => {
                const label = item.poiName || item.name || item.city || ''
                return (
                  <button
                    key={i}
                    type="button"
                    onClick={() => {
                      setLocation(label)
                      setLocResults([])
                    }}
                    className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs text-slate-700 hover:bg-emerald-50 hover:text-emerald-700"
                  >
                    {label}
                  </button>
                )
              })}
            </div>
          )}
        </div>

        {/* 图文配乐 */}
        {mediaType === 'images' && (
          <div>
            <label className="block text-sm font-medium text-slate-700 mb-1.5">
              图文配乐 ID（可选）
            </label>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Music className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  value={musicId}
                  onChange={(e) => setMusicId(e.target.value)}
                  placeholder="listenId 或 musicSid"
                  className="w-full rounded-xl border border-slate-200 pl-9 pr-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                />
              </div>
              <input
                value={bgmQuery}
                onChange={(e) => setBgmQuery(e.target.value)}
                placeholder="搜歌名（留空取推荐）"
                className="w-44 rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={handleSearchBgm}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3.5 py-2 text-sm text-slate-700 hover:bg-slate-50"
              >
                <Search className="h-4 w-4" />
                搜配乐
              </button>
            </div>
            {bgmResults.length > 0 && (
              <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-44 overflow-y-auto">
                {bgmResults.map((b, i) => {
                  const id = b.listen_id || b.music_sid
                  return (
                    <button
                      key={i}
                      type="button"
                      onClick={() => {
                        setMusicId(id)
                        setBgmResults([])
                      }}
                      className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-1.5 text-left text-xs hover:border-emerald-500 hover:bg-emerald-50"
                    >
                      <span className="truncate font-medium text-slate-800">
                        {b.name || id} {b.singer ? `- ${b.singer}` : ''}
                      </span>
                      <span className="ml-2 shrink-0 text-slate-400">{id}</span>
                    </button>
                  )
                })}
              </div>
            )}
          </div>
        )}

        {/* 内容声明与原创声明 */}
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3">
          <div className="flex items-center gap-1.5 text-sm font-medium text-slate-800">
            <Sparkles className="h-4 w-4 text-emerald-600" />
            内容声明与原创设置
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">
                内容声明（默认勾选「含AI生成内容」）
              </label>
              <select
                value={declarationTagType}
                onChange={(e) => setDeclarationTagType(Number(e.target.value))}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
              >
                {declarationTags.map((t) => (
                  <option key={t.tag_type} value={t.tag_type}>
                    {t.tag_name}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-col justify-end gap-2">
              <label className="inline-flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={original}
                  onChange={(e) => setOriginal(e.target.checked)}
                  className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                />
                声明原创
              </label>
              {original && (
                <select
                  value={originalType}
                  onChange={(e) => setOriginalType(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
                >
                  {originalCategories.map((c) => (
                    <option key={c.original_type} value={c.original_type}>
                      原创分类：{c.display_name}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>

          {declarationTagType === 7 && (
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">
                转载来源说明
              </label>
              <input
                value={repostSource}
                onChange={(e) => setRepostSource(e.target.value)}
                placeholder="填写转载来源，例如视频链接或原账号名"
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
          )}
        </div>

        {mediaType === 'video' && (
          <label className="inline-flex items-center gap-2 text-sm text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={waitClip}
              onChange={(e) => setWaitClip(e.target.checked)}
              className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
            />
            等待视频号服务端裁剪完成后再提交发布（推荐）
          </label>
        )}

        <div className="flex items-center justify-end gap-3 pt-2 border-t border-slate-100">
          <button
            type="button"
            disabled={submitting}
            onClick={handleSaveDraft}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <Save className="h-4 w-4" />
            存为草稿
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={handlePublish}
            className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-medium text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            {submitting ? '提交中...' : schedule.trim() ? '提交定时发布' : '立即发布'}
          </button>
        </div>
      </div>
    </div>
  )
}
