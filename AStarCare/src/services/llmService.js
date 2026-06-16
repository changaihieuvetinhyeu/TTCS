const API_BASE = import.meta.env.VITE_API_BASE_URL?.trim() || '/api'

export const DEFAULT_TTS_SETTINGS = {
  gender: 'female',
  age: 'young adult',
  pitch: 'moderate pitch',
  style: '',
}

export const buildVoiceInstruct = (settings = DEFAULT_TTS_SETTINGS) => {
  return [settings.gender, settings.age, settings.pitch, settings.style]
    .map(item => (item || '').trim())
    .filter(Boolean)
    .join(', ')
}

const readError = async (response, fallback) => {
  const text = await response.text().catch(() => '')
  return text || fallback
}

const postJson = async (path, payload, fallbackError) => {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    throw new Error(await readError(response, fallbackError))
  }

  return response.json()
}

export const fileToDataUrl = (file) => {
  if (typeof file === 'string') return Promise.resolve(file)

  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

export const fetchHealth = async () => {
  const response = await fetch(`${API_BASE}/health`)
  if (!response.ok) {
    throw new Error(await readError(response, 'Không thể kiểm tra trạng thái backend'))
  }
  return response.json()
}

export const fetchTTSConfig = async () => {
  const response = await fetch(`${API_BASE}/tts/config`)
  if (!response.ok) {
    throw new Error(await readError(response, 'Không thể tải cấu hình TTS'))
  }
  return response.json()
}

export const generateBotResponse = async (userText, images = [], options = {}) => {
  const question = (userText || '').trim()

  if (images.length > 0) {
    const prompt = question || 'Hãy phân tích nội dung ảnh này bằng tiếng Việt.'
    const answers = []

    for (let index = 0; index < images.length; index += 1) {
      const imageDataUrl = await fileToDataUrl(images[index])
      const payload = await postJson(
        '/vision/test',
        {
          prompt: images.length > 1 ? `${prompt}\nẢnh ${index + 1}/${images.length}.` : prompt,
          image_data_url: imageDataUrl,
        },
        'Không thể gọi API phân tích ảnh'
      )
      answers.push(images.length > 1 ? `Ảnh ${index + 1}: ${payload.answer}` : payload.answer)
    }

    return {
      answer: answers.join('\n\n'),
      citations: [],
      graphFacts: [],
      retrievalMeta: {},
      tts: null,
    }
  }

  const payload = await postJson(
    '/chat',
    {
      question,
      session_id: options.sessionId,
      identity_id: options.identityId,
      top_k: options.topK ?? 5,
      language: options.language ?? 'vi',
      tts_enabled: Boolean(options.ttsEnabled),
      tts_voice_instruct: options.ttsVoiceInstruct,
    },
    'Không thể gọi API chat'
  )

  return {
    answer: payload.answer,
    citations: payload.citations ?? [],
    graphFacts: payload.graph_facts ?? [],
    retrievalMeta: payload.retrieval_meta ?? {},
    tts: payload.tts ?? null,
    raw: payload,
  }
}

export const clearChatHistory = async (sessionId, options = {}) => {
  const params = new URLSearchParams()
  params.set('session_id', sessionId)
  params.set('purge_memory', String(options.purgeMemory ?? true))
  const response = await fetch(`${API_BASE}/chat/history?${params.toString()}`, {
    method: 'DELETE',
  })

  if (!response.ok) {
    throw new Error(await readError(response, 'Không thể xóa lịch sử hội thoại'))
  }

  return response.json()
}

export const testTTS = async ({ text, voiceInstruct, language = 'vi' }) => {
  const response = await fetch(`${API_BASE}/tts/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, voice_instruct: voiceInstruct, language }),
  })
  if (!response.ok) {
    throw new Error(await readError(response, 'Không thể gọi API TTS test'))
  }
  return response.json()
}

export const transcribeAudio = async (audioBlob) => {
  const formData = new FormData()
  formData.append('file', audioBlob, 'recording.webm')
  formData.append('language', 'vi')

  const response = await fetch(`${API_BASE}/asr/transcribe`, {
    method: 'POST',
    body: formData,
  })

  if (!response.ok) {
    throw new Error(await readError(response, 'Không thể chuyển giọng nói thành văn bản'))
  }

  const data = await response.json()
  return data.text
}
