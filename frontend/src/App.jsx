import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Sun,
  Moon,
  Bookmark,
  Download,
  GitBranch,
  ArrowUpRight,
  Search,
  FolderTree,
  Code2,
  ShieldCheck,
  ArrowRight,
  LoaderCircle,
  AlertCircle,
  ExternalLink,
  LayoutDashboard,
  GitCommitHorizontal,
  Users,
  Dna,
  ChevronRight,
  ChevronDown,
  FileCode2,
  Folder,
  Star,
  GitFork,
  Eye,
  Clock3,
  RefreshCw,
  X,
  CalendarDays,
  Activity,
  FileText,
  GitMerge,
  History,
  CheckCircle2,
  Layers,
  Share2,
} from 'lucide-react'

const fmt = (n) => Number(n || 0).toLocaleString()
const pct = (n, total) => (total ? Math.round((n / total) * 100) : 0)

function formatUtcDate(isoValue) {
  if (!isoValue) return '—'
  const parsed = new Date(isoValue)
  if (Number.isNaN(parsed.getTime())) return '—'
  return parsed.toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

function formatTimestampTooltip(isoValue) {
  if (!isoValue) return 'Timestamp unavailable'
  const parsed = new Date(isoValue)
  if (Number.isNaN(parsed.getTime())) return 'Timestamp unavailable'
  return `UTC: ${parsed.toISOString().replace('T', ' ').slice(0, 19)} UTC`
}

function validateGithubUrl(raw) {
  const trimmed = (raw || '').trim()
  if (!trimmed) {
    return { valid: false, error: 'Please enter a public GitHub repository URL.' }
  }
  let normalized = trimmed
  if (/^(www\.)?github\.com\//i.test(normalized)) {
    normalized = `https://${normalized}`
  }
  let parsed
  try {
    parsed = new URL(normalized)
  } catch {
    return {
      valid: false,
      error: 'Enter a valid GitHub repository URL, such as https://github.com/owner/repository.',
    }
  }
  if (!['http:', 'https:'].includes(parsed.protocol)) {
    return { valid: false, error: 'Repository URL must use http:// or https://.' }
  }
  const host = parsed.hostname.toLowerCase()
  if (host !== 'github.com' && host !== 'www.github.com') {
    return { valid: false, error: 'Please enter a URL hosted on github.com.' }
  }
  const parts = parsed.pathname.split('/').filter(Boolean)
  if (parts.length < 2) {
    return {
      valid: false,
      error: 'A GitHub repository URL must include both an owner and repository name (e.g. https://github.com/owner/repository).',
    }
  }
  const owner = parts[0]
  const repoName = parts[1].endsWith('.git') ? parts[1].slice(0, -4) : parts[1]
  const validName = /^[A-Za-z0-9_.-]+$/
  if (!validName.test(owner) || !validName.test(repoName) || ['.', '..'].includes(owner) || ['.', '..'].includes(repoName)) {
    return { valid: false, error: 'The repository owner or name contains invalid characters.' }
  }
  if (parts.length > 2) {
    if (!(parts.length >= 4 && ['tree', 'blob', 'commit'].includes(parts[2]))) {
      return {
        valid: false,
        error: 'Unsupported GitHub URL path. Enter a repository, branch, file, or commit URL.',
      }
    }
  }
  return { valid: true, normalized, owner, repoName }
}

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
const apiFetch = (input, init) =>
  fetch(typeof input === 'string' && input.startsWith('/api') ? `${API_BASE_URL}${input}` : input, init)

const TONE_STYLES = {
  cyan: { stroke: '#22D3EE', fill: '#081822', badgeBg: 'rgba(34,211,238,0.14)', text: '#67E8F9' },
  mint: { stroke: '#2DD4BF', fill: '#081C1C', badgeBg: 'rgba(45,212,191,0.14)', text: '#5EEAD4' },
  indigo: { stroke: '#818CF8', fill: '#101225', badgeBg: 'rgba(129,140,248,0.16)', text: '#A5B4FC' },
  slate: { stroke: '#64748B', fill: '#0E141E', badgeBg: 'rgba(148,163,184,0.14)', text: '#CBD5E1' },
}

function truncateLabel(str, maxLen) {
  const s = String(str || '')
  return s.length > maxLen ? `${s.slice(0, maxLen - 1)}…` : s
}

function GitDiagramGraph({
  graphData,
  repo,
  graphSearch,
  setGraphSearch,
  graphLanguage,
  setGraphLanguage,
  graphType,
  setGraphType,
  graphSelected,
  setGraphSelected,
  graphZoom,
  setGraphZoom,
  onRebuild,
}) {
  const [viewMode, setViewMode] = useState('architecture')
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState('')
  const svgRef = useRef(null)

  const arch = graphData?.architecture
  const rawNodes = graphData?.nodes || []
  const rawEdges = graphData?.edges || []

  const filteredGroups = useMemo(() => {
    const groups = arch?.groups || []
    const q = graphSearch.trim().toLowerCase()
    return groups.filter((g) => {
      const matchesLang =
        graphLanguage === 'all' ||
        (g.languages || []).includes(graphLanguage) ||
        (g.key_files || []).some((f) => f.language === graphLanguage)
      if (!matchesLang) return false
      if (!q) return true
      return (
        g.label.toLowerCase().includes(q) ||
        (g.role || '').toLowerCase().includes(q) ||
        (g.key_files || []).some((f) => f.path.toLowerCase().includes(q) || f.label.toLowerCase().includes(q))
      )
    })
  }, [arch, graphLanguage, graphSearch])

  const visibleModEdges = useMemo(() => {
    const ids = new Set(filteredGroups.map((g) => g.id))
    return (arch?.module_edges || []).filter(
      (e) => ids.has(e.source) && ids.has(e.target) && (graphType === 'all' || e.type === graphType),
    )
  }, [arch, filteredGroups, graphType])

  // Compute clean GitDiagram-style hierarchical layout
  const archLayout = useMemo(() => {
    const count = filteredGroups.length
    const cols = count <= 1 ? 1 : count <= 4 ? 2 : 3
    const rows = Math.max(1, Math.ceil(count / cols))
    const padX = 42
    const gapX = 34
    const gapY = 44
    const cardW = cols === 1 ? 420 : cols === 2 ? 380 : 320
    const svgW = Math.max(920, padX * 2 + cols * cardW + (cols - 1) * gapX)

    const rootW = Math.min(400, svgW - 120)
    const rootH = 66
    const rootX = (svgW - rootW) / 2
    const rootY = 26

    const rowHeights = []
    for (let r = 0; r < rows; r++) {
      const slice = filteredGroups.slice(r * cols, (r + 1) * cols)
      const maxFiles = Math.max(
        1,
        ...slice.map((g) => (g.key_files?.length || 0) + (g.extra_files > 0 ? 1 : 0)),
      )
      rowHeights.push(Math.max(150, 78 + maxFiles * 28 + 16))
    }

    const boxes = {}
    let yCursor = rootY + rootH + 54
    for (let r = 0; r < rows; r++) {
      const slice = filteredGroups.slice(r * cols, (r + 1) * cols)
      const rh = rowHeights[r]
      const rowTotalW = slice.length * cardW + Math.max(0, slice.length - 1) * gapX
      const startX = (svgW - rowTotalW) / 2
      slice.forEach((g, idx) => {
        boxes[g.id] = { x: startX + idx * (cardW + gapX), y: yCursor, w: cardW, h: rh, row: r, col: idx }
      })
      yCursor += rh + gapY
    }

    const svgH = Math.max(460, yCursor + 34)
    return { svgW, svgH, rootBox: { x: rootX, y: rootY, w: rootW, h: rootH }, boxes, cols }
  }, [filteredGroups])

  // Dependency detail view layout (layered by connectivity)
  const depLayout = useMemo(() => {
    const q = graphSearch.trim().toLowerCase()
    const visible = rawNodes
      .filter((n) => (graphLanguage === 'all' || n.language === graphLanguage) && n.path.toLowerCase().includes(q))
      .slice(0, 90)
    const ids = new Set(visible.map((n) => n.id))
    const shownEdges = rawEdges.filter(
      (e) => ids.has(e.source) && ids.has(e.target) && (graphType === 'all' || e.type === graphType),
    )
    const inCount = {}
    const outCount = {}
    shownEdges.forEach((e) => {
      outCount[e.source] = (outCount[e.source] || 0) + 1
      inCount[e.target] = (inCount[e.target] || 0) + 1
    })
    // Group into 3 architectural tiers: Entry/Consumers -> Connectors -> Core/Shared Targets
    const tiers = [[], [], []]
    visible.forEach((n) => {
      const inc = inCount[n.id] || 0
      const out = outCount[n.id] || 0
      if (out > 0 && inc === 0) tiers[0].push(n)
      else if (inc > 0 && out === 0) tiers[2].push(n)
      else tiers[1].push(n)
    })
    const nonEmptyTiers = tiers.filter((t) => t.length > 0)
    const cardW = 190
    const cardH = 48
    const gapX = 28
    const gapY = 74
    const maxPerRow = 5
    const pos = {}
    let yCursor = 46
    const tierLabels = ['Entry & Consumers', 'Internal Modules', 'Shared & Core Dependencies']
    const tierHeaders = []

    tiers.forEach((tier, tIdx) => {
      if (!tier.length) return
      tierHeaders.push({ y: yCursor - 14, label: tierLabels[tIdx] })
      const subRows = Math.ceil(tier.length / maxPerRow)
      for (let sr = 0; sr < subRows; sr++) {
        const chunk = tier.slice(sr * maxPerRow, (sr + 1) * maxPerRow)
        const totalW = chunk.length * cardW + (chunk.length - 1) * gapX
        const startX = Math.max(44, (1120 - totalW) / 2)
        chunk.forEach((n, idx) => {
          pos[n.id] = { x: startX + idx * (cardW + gapX), y: yCursor, w: cardW, h: cardH }
        })
        yCursor += cardH + 26
      }
      yCursor += gapY - 26
    })

    const maxX = Math.max(1120, ...Object.values(pos).map((p) => p.x + p.w + 48))
    const maxY = Math.max(420, yCursor + 36)
    return { visible, shownEdges, pos, tierHeaders, svgW: maxX, svgH: maxY, nonEmptyCount: nonEmptyTiers.length }
  }, [rawNodes, rawEdges, graphLanguage, graphSearch, graphType])

  const selectedGroup = useMemo(
    () => (arch?.groups || []).find((g) => g.id === graphSelected) || null,
    [arch, graphSelected],
  )
  const selectedFile = useMemo(() => {
    if (!graphSelected || selectedGroup) return null
    for (const g of arch?.groups || []) {
      const found = (g.key_files || []).find((f) => f.id === graphSelected)
      if (found) return { ...found, groupLabel: g.label }
    }
    const raw = rawNodes.find((n) => n.id === graphSelected)
    return raw ? { ...raw, groupLabel: raw.path.includes('/') ? raw.path.split('/')[0] : 'Root' } : null
  }, [arch, rawNodes, graphSelected, selectedGroup])

  const connectedIds = useMemo(() => {
    if (!graphSelected) return new Set()
    const set = new Set([graphSelected])
    if (viewMode === 'architecture') {
      visibleModEdges.forEach((e) => {
        if (e.source === graphSelected || e.target === graphSelected) {
          set.add(e.source)
          set.add(e.target)
        }
      })
    } else {
      depLayout.shownEdges.forEach((e) => {
        if (e.source === graphSelected || e.target === graphSelected) {
          set.add(e.source)
          set.add(e.target)
        }
      })
    }
    return set
  }, [graphSelected, viewMode, visibleModEdges, depLayout])

  async function downloadGraphPng() {
    if (!svgRef.current || downloading) return
    setDownloading(true)
    setDownloadError('')
    try {
      const svgEl = svgRef.current
      const clone = svgEl.cloneNode(true)
      const vb = (svgEl.getAttribute('viewBox') || '0 0 1000 600').split(/\s+/).map(Number)
      const w = vb[2] || 1000
      const h = vb[3] || 600
      clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
      clone.setAttribute('width', String(w))
      clone.setAttribute('height', String(h))
      clone.style.background = '#05070B'

      // Embed explicit font styling so exported PNG renders cleanly outside the app
      const styleNode = document.createElementNS('http://www.w3.org/2000/svg', 'style')
      styleNode.textContent =
        'text { font-family: "DM Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }'
      clone.insertBefore(styleNode, clone.firstChild)

      const serializer = new XMLSerializer()
      const svgString = serializer.serializeToString(clone)
      const svgBlob = new Blob([svgString], { type: 'image/svg+xml;charset=utf-8' })
      const blobUrl = URL.createObjectURL(svgBlob)

      await new Promise((resolve, reject) => {
        const img = new Image()
        img.onload = () => {
          try {
            const scale = 2
            const canvas = document.createElement('canvas')
            canvas.width = Math.round(w * scale)
            canvas.height = Math.round(h * scale)
            const ctx = canvas.getContext('2d')
            if (!ctx) throw new Error('Canvas 2D context is unavailable.')
            ctx.fillStyle = '#05070B'
            ctx.fillRect(0, 0, canvas.width, canvas.height)
            ctx.scale(scale, scale)
            ctx.drawImage(img, 0, 0, w, h)
            URL.revokeObjectURL(blobUrl)
            canvas.toBlob((pngBlob) => {
              if (!pngBlob) {
                reject(new Error('Could not encode PNG image.'))
                return
              }
              const pngUrl = URL.createObjectURL(pngBlob)
              const link = document.createElement('a')
              link.href = pngUrl
              link.download = `${repo.owner}-${repo.name}-core-relationship-graph.png`
              document.body.appendChild(link)
              link.click()
              link.remove()
              setTimeout(() => URL.revokeObjectURL(pngUrl), 1500)
              resolve()
            }, 'image/png')
          } catch (err) {
            URL.revokeObjectURL(blobUrl)
            reject(err)
          }
        }
        img.onerror = () => {
          URL.revokeObjectURL(blobUrl)
          reject(new Error('Could not render graph image for PNG download.'))
        }
        img.src = blobUrl
      })
    } catch (err) {
      setDownloadError(err?.message || 'Failed to download graph image.')
    } finally {
      setDownloading(false)
    }
  }

  const allLanguages = useMemo(() => {
    const s = new Set(Object.keys(graphData?.stats?.languages || {}))
    ;(arch?.groups || []).forEach((g) => (g.languages || []).forEach((l) => s.add(l)))
    return Array.from(s).sort()
  }, [graphData, arch])

  return (
    <>
      <div className="graph-toolbar">
        <div className="graph-mode-tabs" role="tablist" aria-label="Graph view mode">
          <button
            type="button"
            className={viewMode === 'architecture' ? 'active' : ''}
            onClick={() => {
              setViewMode('architecture')
              setGraphSelected(null)
            }}
          >
            <Layers size={13} /> Architecture Diagram
          </button>
          <button
            type="button"
            className={viewMode === 'dependencies' ? 'active' : ''}
            onClick={() => {
              setViewMode('dependencies')
              setGraphSelected(null)
            }}
          >
            <Share2 size={13} /> File Dependencies ({rawNodes.length})
          </button>
        </div>

        <div className="graph-actions">
          <button
            type="button"
            className="apply-button download-graph-btn"
            onClick={downloadGraphPng}
            disabled={downloading}
          >
            {downloading ? <LoaderCircle className="spin" size={14} /> : <Download size={14} />}
            {downloading ? 'Exporting PNG…' : 'Download PNG'}
          </button>
          <button type="button" className="outline-button" onClick={onRebuild}>
            <RefreshCw size={13} /> Rebuild graph
          </button>
        </div>
      </div>

      {downloadError && (
        <div className="feedback error">
          <AlertCircle size={15} /> {downloadError}
        </div>
      )}

      <div className="graph-controls">
        <input
          value={graphSearch}
          onChange={(e) => setGraphSearch(e.target.value)}
          placeholder="Filter modules, roles, or files…"
        />
        <select value={graphLanguage} onChange={(e) => setGraphLanguage(e.target.value)}>
          <option value="all">All languages</option>
          {allLanguages.map((lang) => (
            <option key={lang} value={lang}>
              {lang}
            </option>
          ))}
        </select>
        <select value={graphType} onChange={(e) => setGraphType(e.target.value)}>
          <option value="all">All connections</option>
          <option value="import">Imports</option>
          <option value="include">Local includes</option>
        </select>
        <button type="button" className="outline-button" onClick={() => setGraphZoom((z) => Math.min(1.6, +(z + 0.15).toFixed(2)))}>
          Zoom +
        </button>
        <button type="button" className="outline-button" onClick={() => setGraphZoom((z) => Math.max(0.6, +(z - 0.15).toFixed(2)))}>
          Zoom −
        </button>
        <button
          type="button"
          className="outline-button"
          onClick={() => {
            setGraphZoom(1)
            setGraphSelected(null)
            setGraphSearch('')
            setGraphLanguage('all')
            setGraphType('all')
          }}
        >
          Reset
        </button>
      </div>

      <div className="graph-legend">
        <span>
          <i className="gdot cyan" /> Frontend / Core / Import
        </span>
        <span>
          <i className="gdot mint" /> Backend / API / Include
        </span>
        <span>
          <i className="gdot indigo" /> Entry / Config / Data
        </span>
        <span>
          <i className="gdot slate" /> Tests / Docs
        </span>
        <span className="legend-metrics">
          {arch?.groups?.length || 0} modules · {arch?.summary?.total_files || 0} files ·{' '}
          {graphData?.stats?.edges || 0} static links
        </span>
      </div>

      <div className="graph-stage gitdiagram-stage">
        {viewMode === 'architecture' ? (
          filteredGroups.length > 0 ? (
            <svg
              ref={svgRef}
              viewBox={`0 0 ${archLayout.svgW} ${archLayout.svgH}`}
              style={{ width: `${graphZoom * 100}%`, minWidth: '100%', height: 'auto' }}
              role="img"
              aria-label={`Core relationship architecture diagram for ${repo.full_name}`}
            >
              <defs>
                <pattern id="rt-grid" width="32" height="32" patternUnits="userSpaceOnUse">
                  <path d="M 32 0 L 0 0 0 32" fill="none" stroke="rgba(148,163,184,0.06)" strokeWidth="1" />
                </pattern>
                <marker id="rt-arrow-cyan" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                  <path d="M0,1 L7,4 L0,7 Z" fill="#22D3EE" />
                </marker>
                <marker id="rt-arrow-mint" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                  <path d="M0,1 L7,4 L0,7 Z" fill="#2DD4BF" />
                </marker>
              </defs>

              <rect x="0" y="0" width={archLayout.svgW} height={archLayout.svgH} fill="#05070B" />
              <rect x="0" y="0" width={archLayout.svgW} height={archLayout.svgH} fill="url(#rt-grid)" />

              {/* Root-to-module structural containment lines */}
              {(() => {
                const rb = archLayout.rootBox
                const rootMidX = rb.x + rb.w / 2
                const rootBottomY = rb.y + rb.h
                const busY = rootBottomY + 24
                const topRow = filteredGroups.slice(0, archLayout.cols)
                const xs = topRow.map((g) => {
                  const b = archLayout.boxes[g.id]
                  return b ? b.x + b.w / 2 : rootMidX
                })
                return (
                  <g opacity={graphSelected ? 0.35 : 0.85}>
                    <line x1={rootMidX} y1={rootBottomY} x2={rootMidX} y2={busY} stroke="#1E4B5E" strokeWidth="1.5" />
                    {xs.length > 1 && (
                      <line
                        x1={Math.min(...xs)}
                        y1={busY}
                        x2={Math.max(...xs)}
                        y2={busY}
                        stroke="#1E4B5E"
                        strokeWidth="1.5"
                      />
                    )}
                    {topRow.map((g) => {
                      const b = archLayout.boxes[g.id]
                      if (!b) return null
                      const cx = b.x + b.w / 2
                      return (
                        <line
                          key={`trunk-${g.id}`}
                          x1={cx}
                          y1={busY}
                          x2={cx}
                          y2={b.y}
                          stroke="#1E4B5E"
                          strokeWidth="1.5"
                          strokeDasharray="4 4"
                        />
                      )
                    })}
                  </g>
                )
              })()}

              {/* Root Repository Node */}
              {(() => {
                const rb = archLayout.rootBox
                return (
                  <g>
                    <rect
                      x={rb.x}
                      y={rb.y}
                      width={rb.w}
                      height={rb.h}
                      rx="12"
                      fill="#0B1622"
                      stroke="#22D3EE"
                      strokeWidth="1.6"
                    />
                    <text
                      x={rb.x + rb.w / 2}
                      y={rb.y + 27}
                      textAnchor="middle"
                      fill="#F1F8FC"
                      fontSize="15"
                      fontWeight="700"
                    >
                      {truncateLabel(arch?.root?.full_name || repo.full_name, 38)}
                    </text>
                    <text
                      x={rb.x + rb.w / 2}
                      y={rb.y + 47}
                      textAnchor="middle"
                      fill="#7DD3FC"
                      fontSize="11"
                    >
                      {`${arch?.root?.default_branch || repo.default_branch || 'main'}  ·  ${fmt(arch?.root?.file_count)} files  ·  ${filteredGroups.length} modules`}
                    </text>
                  </g>
                )
              })()}

              {/* Cross-module verified dependency edges */}
              {visibleModEdges.map((edge, idx) => {
                const sb = archLayout.boxes[edge.source]
                const tb = archLayout.boxes[edge.target]
                if (!sb || !tb) return null
                const sCx = sb.x + sb.w / 2
                const sCy = sb.y + sb.h / 2
                const tCx = tb.x + tb.w / 2
                const tCy = tb.y + tb.h / 2
                const dx = tCx - sCx
                const dy = tCy - sCy
                let x1, y1, x2, y2
                if (Math.abs(dx) >= Math.abs(dy)) {
                  x1 = dx > 0 ? sb.x + sb.w : sb.x
                  y1 = sCy
                  x2 = dx > 0 ? tb.x : tb.x + tb.w
                  y2 = tCy
                } else {
                  x1 = sCx
                  y1 = dy > 0 ? sb.y + sb.h : sb.y
                  x2 = tCx
                  y2 = dy > 0 ? tb.y : tb.y + tb.h
                }
                const midX = (x1 + x2) / 2
                const midY = (y1 + y2) / 2 - (Math.abs(dy) < 20 ? 22 : 0)
                const pathD = `M ${x1} ${y1} Q ${midX} ${midY} ${x2} ${y2}`
                const isHighlighted = !graphSelected || (connectedIds.has(edge.source) && connectedIds.has(edge.target))
                const stroke = edge.type === 'include' ? '#2DD4BF' : '#22D3EE'
                const marker = edge.type === 'include' ? 'url(#rt-arrow-mint)' : 'url(#rt-arrow-cyan)'

                return (
                  <g key={`me-${idx}`} opacity={isHighlighted ? 0.95 : 0.14}>
                    <path d={pathD} fill="none" stroke={stroke} strokeWidth="2" markerEnd={marker} />
                    <rect
                      x={midX - 24}
                      y={midY - 10}
                      width="48"
                      height="18"
                      rx="9"
                      fill="#05070B"
                      stroke={stroke}
                      strokeWidth="1"
                    />
                    <text x={midX} y={midY + 3} textAnchor="middle" fill="#E6F6FC" fontSize="9.5" fontWeight="600">
                      {`${edge.count} ${edge.type === 'include' ? 'inc' : 'imp'}`}
                    </text>
                    <title>{`${edge.type} (${edge.count}): ${(edge.samples || []).join(', ')}`}</title>
                  </g>
                )
              })}

              {/* Module container cards */}
              {filteredGroups.map((g) => {
                const b = archLayout.boxes[g.id]
                if (!b) return null
                const tone = TONE_STYLES[g.tone] || TONE_STYLES.cyan
                const isSelected = graphSelected === g.id
                const isActive = !graphSelected || connectedIds.has(g.id) || (g.key_files || []).some((f) => f.id === graphSelected)
                return (
                  <g key={g.id} opacity={isActive ? 1 : 0.28}>
                    <rect
                      x={b.x}
                      y={b.y}
                      width={b.w}
                      height={b.h}
                      rx="11"
                      fill={tone.fill}
                      stroke={isSelected ? '#F8FAFC' : tone.stroke}
                      strokeWidth={isSelected ? '2.2' : '1.3'}
                      style={{ cursor: 'pointer' }}
                      onClick={() => setGraphSelected(graphSelected === g.id ? null : g.id)}
                    />
                    {/* Module Header */}
                    <rect
                      x={b.x + 1}
                      y={b.y + 1}
                      width={b.w - 2}
                      height="48"
                      rx="10"
                      fill="rgba(5,7,11,0.58)"
                      style={{ cursor: 'pointer' }}
                      onClick={() => setGraphSelected(graphSelected === g.id ? null : g.id)}
                    />
                    <line x1={b.x} y1={b.y + 49} x2={b.x + b.w} y2={b.y + 49} stroke={tone.stroke} strokeOpacity="0.35" />
                    <text
                      x={b.x + 14}
                      y={b.y + 22}
                      fill="#F1F8FC"
                      fontSize="13"
                      fontWeight="700"
                      style={{ cursor: 'pointer' }}
                      onClick={() => setGraphSelected(graphSelected === g.id ? null : g.id)}
                    >
                      {truncateLabel(g.label, 28)}
                    </text>
                    <text x={b.x + 14} y={b.y + 39} fill={tone.text} fontSize="10" fontWeight="600">
                      {`${g.role}  ·  ${g.file_count} files`}
                    </text>
                    {g.internal_edges > 0 && (
                      <text x={b.x + b.w - 12} y={b.y + 39} textAnchor="end" fill="#8FA3B8" fontSize="9.5">
                        {`${g.internal_edges} internal`}
                      </text>
                    )}

                    {/* Key File Pills */}
                    {(g.key_files || []).map((f, fIdx) => {
                      const fy = b.y + 60 + fIdx * 28
                      const fSelected = graphSelected === f.id
                      const deg = (f.in_degree || 0) + (f.out_degree || 0)
                      return (
                        <g
                          key={f.id}
                          style={{ cursor: 'pointer' }}
                          onClick={(e) => {
                            e.stopPropagation()
                            setGraphSelected(fSelected ? null : f.id)
                          }}
                        >
                          <rect
                            x={b.x + 12}
                            y={fy}
                            width={b.w - 24}
                            height="22"
                            rx="6"
                            fill={fSelected ? 'rgba(34,211,238,0.22)' : 'rgba(255,255,255,0.04)'}
                            stroke={fSelected ? '#22D3EE' : 'rgba(255,255,255,0.09)'}
                            strokeWidth="1"
                          />
                          <circle cx={b.x + 22} cy={fy + 11} r="2.8" fill={tone.stroke} />
                          <text x={b.x + 31} y={fy + 14.5} fill="#DCE8F4" fontSize="10.5">
                            {truncateLabel(f.rel_path || f.label, 30)}
                          </text>
                          <text x={b.x + b.w - 18} y={fy + 14.5} textAnchor="end" fill="#7D93A8" fontSize="9">
                            {deg > 0 ? `${deg} links` : f.language}
                          </text>
                          <title>{`${f.path} (${f.language}) · in:${f.in_degree} out:${f.out_degree}`}</title>
                        </g>
                      )
                    })}

                    {g.extra_files > 0 && (
                      <text
                        x={b.x + 16}
                        y={b.y + 60 + (g.key_files?.length || 0) * 28 + 14}
                        fill="#7B8FA4"
                        fontSize="10"
                        fontStyle="italic"
                      >
                        {`+ ${g.extra_files} additional file${g.extra_files === 1 ? '' : 's'} in module`}
                      </text>
                    )}
                  </g>
                )
              })}
            </svg>
          ) : (
            <div className="empty">No modules matched the active filter. Reset filters to view all modules.</div>
          )
        ) : depLayout.visible.length > 0 ? (
          <svg
            ref={svgRef}
            viewBox={`0 0 ${depLayout.svgW} ${depLayout.svgH}`}
            style={{ width: `${graphZoom * 100}%`, minWidth: '100%', height: 'auto' }}
            role="img"
            aria-label={`File dependency graph for ${repo.full_name}`}
          >
            <defs>
              <marker id="rt-dep-cyan" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
                <path d="M0,0.5 L6.5,3.5 L0,6.5 Z" fill="#22D3EE" />
              </marker>
              <marker id="rt-dep-mint" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
                <path d="M0,0.5 L6.5,3.5 L0,6.5 Z" fill="#2DD4BF" />
              </marker>
            </defs>
            <rect x="0" y="0" width={depLayout.svgW} height={depLayout.svgH} fill="#05070B" />
            {depLayout.tierHeaders.map((th, idx) => (
              <text key={idx} x="44" y={th.y} fill="#67E8F9" fontSize="11" fontWeight="700" letterSpacing="1">
                {th.label.toUpperCase()}
              </text>
            ))}
            {depLayout.shownEdges.map((e, i) => {
              const a = depLayout.pos[e.source]
              const b = depLayout.pos[e.target]
              if (!a || !b) return null
              const x1 = a.x + a.w / 2
              const y1 = a.y + a.h
              const x2 = b.x + b.w / 2
              const y2 = b.y
              const cY = (y1 + y2) / 2
              const active = !graphSelected || (connectedIds.has(e.source) && connectedIds.has(e.target))
              return (
                <path
                  key={i}
                  d={`M ${x1} ${y1} C ${x1} ${cY}, ${x2} ${cY}, ${x2} ${y2}`}
                  fill="none"
                  stroke={e.type === 'include' ? '#2DD4BF' : '#22D3EE'}
                  strokeWidth="1.5"
                  opacity={active ? 0.85 : 0.12}
                  markerEnd={e.type === 'include' ? 'url(#rt-dep-mint)' : 'url(#rt-dep-cyan)'}
                >
                  <title>{`${e.type}: ${e.source} → ${e.target} (${e.detail})`}</title>
                </path>
              )
            })}
            {depLayout.visible.map((n) => {
              const p = depLayout.pos[n.id]
              if (!p) return null
              const sel = graphSelected === n.id
              const active = !graphSelected || connectedIds.has(n.id)
              return (
                <g
                  key={n.id}
                  style={{ cursor: 'pointer' }}
                  opacity={active ? 1 : 0.24}
                  onClick={() => setGraphSelected(sel ? null : n.id)}
                >
                  <rect
                    x={p.x}
                    y={p.y}
                    width={p.w}
                    height={p.h}
                    rx="8"
                    fill={sel ? '#0D2636' : '#0B1220'}
                    stroke={sel ? '#22D3EE' : '#26384D'}
                    strokeWidth={sel ? '1.8' : '1.1'}
                  />
                  <text x={p.x + 10} y={p.y + 20} fill="#EEF6FC" fontSize="11.5" fontWeight="600">
                    {truncateLabel(n.label, 24)}
                  </text>
                  <text x={p.x + 10} y={p.y + 36} fill="#7DD3FC" fontSize="9.5">
                    {truncateLabel(n.path.includes('/') ? n.path.split('/').slice(0, -1).join('/') : n.language, 28)}
                  </text>
                  <title>{`${n.path} (${n.language})`}</title>
                </g>
              )
            })}
          </svg>
        ) : (
          <div className="empty">
            No static source file imports were detected in the scanned sample. Switch to Architecture Diagram to explore the repository structure.
          </div>
        )}
      </div>

      {selectedGroup && (
        <div className="panel graph-detail">
          <div className="panel-head">
            <div>
              <span className="kicker">{selectedGroup.role.toUpperCase()}</span>
              <h3>{selectedGroup.label}</h3>
            </div>
            {selectedGroup.path && (
              <button
                type="button"
                className="small-action"
                onClick={() =>
                  window.open(
                    `${repo.html_url}/tree/${encodeURIComponent(repo.default_branch || 'main')}/${selectedGroup.path}`,
                    '_blank',
                    'noopener',
                  )
                }
              >
                Open folder on GitHub ↗
              </button>
            )}
          </div>
          <p className="muted-note">
            {selectedGroup.file_count} files · Languages: {(selectedGroup.languages || []).join(', ') || '—'} ·{' '}
            {selectedGroup.internal_edges} internal links · {selectedGroup.in_degree} incoming · {selectedGroup.out_degree} outgoing
          </p>
          {visibleModEdges
            .filter((e) => e.source === selectedGroup.id || e.target === selectedGroup.id)
            .map((e, i) => (
              <small key={i}>
                {e.type} ({e.count}): {e.source.replace('group:', '')} → {e.target.replace('group:', '')}
                {e.samples?.length ? ` · ${e.samples.join(', ')}` : ''}
              </small>
            ))}
        </div>
      )}

      {selectedFile && (
        <div className="panel graph-detail">
          <div className="panel-head">
            <div>
              <span className="kicker">{selectedFile.groupLabel}</span>
              <h3>{selectedFile.path}</h3>
            </div>
            <button
              type="button"
              className="small-action"
              onClick={() =>
                window.open(
                  `${repo.html_url}/blob/${encodeURIComponent(repo.default_branch || 'main')}/${selectedFile.path}`,
                  '_blank',
                  'noopener',
                )
              }
            >
              Open file on GitHub ↗
            </button>
          </div>
          <p className="muted-note">
            Language: {selectedFile.language} · Incoming dependencies:{' '}
            {rawEdges.filter((e) => e.target === selectedFile.path).length} · Outgoing references:{' '}
            {rawEdges.filter((e) => e.source === selectedFile.path).length}
          </p>
          {rawEdges
            .filter((e) => e.source === selectedFile.path || e.target === selectedFile.path)
            .map((e, i) => (
              <small key={i}>
                {e.type}: {e.source} → {e.target} ({e.detail})
              </small>
            ))}
        </div>
      )}

      <div className="panel">
        <div className="panel-head">
          <h3>Analysis scope & parser coverage</h3>
          <span>
            {graphData?.stats?.source_files || 0} source files parsed · {graphData?.stats?.edges || 0} static edges
          </span>
        </div>
        <p className="muted-note">
          Architecture containers reflect the repository's actual Git tree; directed connections are extracted statically
          from Python, JavaScript/TypeScript, Java, and C/C++ imports/includes. No relationships are fabricated.
          {graphData?.stats?.rate_limit_capped
            ? ' Source blob parsing was bounded to preserve GitHub API rate-limit quota.'
            : ''}
        </p>
      </div>
    </>
  )
}

function App() {
  const [savedItems, setSavedItems] = useState([])
  const [savedHistory, setSavedHistory] = useState(null)
  const [savedHistoryName, setSavedHistoryName] = useState('')
  const [showSaved, setShowSaved] = useState(false)
  const [showSettings, setShowSettings] = useState(false)
  const [savePending, setSavePending] = useState(false)
  const [saveNotice, setSaveNotice] = useState('')
  const [settings, setSettings] = useState({
    theme: 'dark',
    default_dashboard: 'overview',
    analysis_per_page: 30,
    export_format: 'pdf',
  })

  const [url, setUrl] = useState('')
  const [status, setStatus] = useState('idle')
  const [error, setError] = useState('')
  const [repo, setRepo] = useState(null)
  const [analysis, setAnalysis] = useState(null)
  const [analysisStatus, setAnalysisStatus] = useState('idle')
  const [tab, setTab] = useState('overview')

  const [exportingFormat, setExportingFormat] = useState('')
  const [exportError, setExportError] = useState('')
  const exportMenuRef = useRef(null)
  const analysisCacheRef = useRef(new Map())

  const [page, setPage] = useState(1)
  const [query, setQuery] = useState('')
  const [author, setAuthor] = useState('')
  const [sort, setSort] = useState('newest')
  const [since, setSince] = useState('')
  const [until, setUntil] = useState('')
  const [selectedCommit, setSelectedCommit] = useState(null)
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [treeOpen, setTreeOpen] = useState({})

  const [filePath, setFilePath] = useState('')
  const [fileHistory, setFileHistory] = useState(null)
  const [fileHistoryPage, setFileHistoryPage] = useState(1)
  const [fileRevision, setFileRevision] = useState(null)
  const [fileCompare, setFileCompare] = useState(null)
  const [fileRefA, setFileRefA] = useState('')
  const [fileRefB, setFileRefB] = useState('')
  const [historyLoading, setHistoryLoading] = useState(false)
  const [forkData, setForkData] = useState(null)
  const [forkLoading, setForkLoading] = useState(false)
  const [refsData, setRefsData] = useState(null)
  const [snapshot, setSnapshot] = useState(null)
  const [snapshotLoading, setSnapshotLoading] = useState(false)
  const [snapshotRef, setSnapshotRef] = useState('')
  const [snapshotB, setSnapshotB] = useState('')
  const [snapshotDate, setSnapshotDate] = useState('')
  const [snapshotCompare, setSnapshotCompare] = useState(null)
  const [historyError, setHistoryError] = useState('')

  const [healthData, setHealthData] = useState(null)
  const [healthLoading, setHealthLoading] = useState(false)
  const [graphData, setGraphData] = useState(null)
  const [graphLoading, setGraphLoading] = useState(false)
  const [graphSearch, setGraphSearch] = useState('')
  const [graphLanguage, setGraphLanguage] = useState('all')
  const [graphType, setGraphType] = useState('all')
  const [graphSelected, setGraphSelected] = useState(null)
  const [graphZoom, setGraphZoom] = useState(1)

  useEffect(() => {
    const theme = settings.theme || 'dark'
    document.documentElement.dataset.theme = theme
  }, [settings.theme])

  // Load persisted saved repositories and user settings on startup
  useEffect(() => {
    refreshSaved()
    loadSettings()
  }, [])

  // Keep browser Back/Forward navigation synchronized with landing vs workspace view
  useEffect(() => {
    const onPopState = (event) => {
      const state = event.state
      if (!state || state.view === 'landing') {
        setRepo(null)
        setStatus('idle')
        setError('')
        setExportError('')
        setShowSaved(false)
      } else if (state.view === 'repo' && state.repoKey) {
        const cached = analysisCacheRef.current.get(state.repoKey)
        if (cached) {
          setRepo(cached.repo)
          setAnalysis(cached.analysis)
          setAnalysisStatus('success')
          setStatus('success')
        }
      }
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  const displayRepo = useMemo(() => {
    if (!repo) return null
    if (analysis?.repository) {
      return { ...repo, ...analysis.repository }
    }
    return repo
  }, [repo, analysis])

  const isCurrentSaved = useMemo(() => {
    if (!displayRepo) return false
    const key = `${displayRepo.owner}/${displayRepo.name}`.toLowerCase()
    return savedItems.some((item) => (item.full_name || `${item.owner}/${item.name}`).toLowerCase() === key)
  }, [displayRepo, savedItems])

  function resetModuleState() {
    setSelectedCommit(null)
    setDetail(null)
    setFilePath('')
    setFileHistory(null)
    setFileRevision(null)
    setFileCompare(null)
    setForkData(null)
    setRefsData(null)
    setSnapshot(null)
    setSnapshotCompare(null)
    setHealthData(null)
    setGraphData(null)
    setGraphSelected(null)
    setHistoryError('')
    setExportError('')
    setSaveNotice('')
  }

  function goBackToLanding() {
    setRepo(null)
    setStatus('idle')
    setError('')
    setExportError('')
    setSaveNotice('')
    setShowSaved(false)
    try {
      window.history.pushState({ view: 'landing' }, '', '#home')
    } catch {
      // Ignore history API restrictions in embedded frames
    }
  }

  async function refreshSaved() {
    try {
      const r = await apiFetch('/api/saved-repositories')
      const d = await r.json()
      if (r.ok) setSavedItems(d.items || [])
    } catch {
      // Keep existing saved items if network temporarily fails
    }
  }

  async function toggleSaveCurrent() {
    if (!displayRepo || savePending) return
    setSavePending(true)
    setSaveNotice('')
    setError('')
    const owner = displayRepo.owner
    const name = displayRepo.name
    try {
      if (isCurrentSaved) {
        const r = await apiFetch(`/api/saved-repositories/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`, {
          method: 'DELETE',
        })
        const d = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(d.detail || 'Could not remove repository from saved list.')
        await refreshSaved()
        setSaveNotice('Removed from saved repositories.')
      } else {
        const r = await apiFetch(`/api/saved-repositories/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`, {
          method: 'POST',
        })
        const d = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(d.detail || 'Could not save repository.')
        await refreshSaved()
        setSaveNotice('Repository saved.')
      }
    } catch (e) {
      setError(e.message || 'Save operation failed.')
    } finally {
      setSavePending(false)
    }
  }

  async function removeSaved(owner, name) {
    if (!confirm(`Remove ${owner}/${name} from saved repositories?`)) return
    try {
      const r = await apiFetch(`/api/saved-repositories/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`, {
        method: 'DELETE',
      })
      if (!r.ok) {
        const d = await r.json().catch(() => ({}))
        throw new Error(d.detail || 'Could not remove saved repository.')
      }
      await refreshSaved()
    } catch (e) {
      setError(e.message || 'Could not remove saved repository.')
    }
  }

  async function openValidatedRepo(validatedRepo, forceRefresh = false) {
    const repoKey = `${validatedRepo.owner}/${validatedRepo.name}`.toLowerCase()
    resetModuleState()
    setRepo(validatedRepo)
    setStatus('success')
    setTab(settings.default_dashboard || 'overview')
    try {
      window.history.pushState({ view: 'repo', repoKey }, '', `#repo/${validatedRepo.owner}/${validatedRepo.name}`)
    } catch {
      // Ignore history API restrictions
    }

    const cached = !forceRefresh ? analysisCacheRef.current.get(repoKey) : null
    if (cached) {
      setRepo(cached.repo)
      setAnalysis(cached.analysis)
      setAnalysisStatus('success')
      setPage(1)
      return
    }
    await loadAnalysis(validatedRepo, 1, forceRefresh)
  }

  async function reopenSaved(owner, name) {
    const targetUrl = `https://github.com/${owner}/${name}`
    setUrl(targetUrl)
    setShowSaved(false)
    setError('')
    const repoKey = `${owner}/${name}`.toLowerCase()
    const cached = analysisCacheRef.current.get(repoKey)
    if (cached) {
      await openValidatedRepo(cached.repo, false)
      return
    }
    setStatus('loading')
    try {
      const r = await apiFetch('/api/repositories/validate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: targetUrl }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || 'Unable to reopen this repository.')
      await openValidatedRepo(d, false)
    } catch (e) {
      setError(e.message || 'Unable to reopen this repository.')
      setStatus('error')
    }
  }

  async function loadSettings() {
    try {
      const r = await apiFetch('/api/settings')
      const d = await r.json()
      if (r.ok && d.settings) setSettings((x) => ({ ...x, ...d.settings }))
    } catch {}
  }

  async function saveSettings() {
    const r = await apiFetch('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings),
    })
    const d = await r.json().catch(() => ({}))
    if (!r.ok) {
      setError(d.detail || 'Settings save failed.')
      return
    }
    setSettings((x) => ({ ...x, ...d.settings }))
    setShowSettings(false)
  }

  async function toggleTheme() {
    const next = (settings.theme || 'dark') === 'dark' ? 'light' : 'dark'
    const updated = { ...settings, theme: next }
    setSettings(updated)
    try {
      const r = await apiFetch('/api/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updated),
      })
      if (r.ok) {
        const d = await r.json()
        setSettings((x) => ({ ...x, ...d.settings }))
      }
    } catch {}
  }

  async function analyze(e) {
    e?.preventDefault()
    if (status === 'loading') return
    const check = validateGithubUrl(url)
    if (!check.valid) {
      setError(check.error)
      setStatus('error')
      return
    }
    setStatus('loading')
    setError('')
    setRepo(null)
    setAnalysis(null)
    resetModuleState()
    try {
      const r = await apiFetch('/api/repositories/validate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: check.normalized }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || 'Unable to validate this repository.')
      await openValidatedRepo(d, false)
    } catch (err) {
      setError(err.message || 'Something went wrong while validating this repository.')
      setStatus('error')
    }
  }

  async function loadAnalysis(r = displayRepo, p = page, forceRefresh = false) {
    if (!r) return
    setAnalysisStatus('loading')
    setError('')
    try {
      const params = new URLSearchParams({
        page: String(p),
        per_page: String(settings.analysis_per_page || 30),
        sort,
      })
      if (query) params.set('q', query)
      if (author) params.set('author', author)
      if (since) params.set('since', new Date(since).toISOString())
      if (until) params.set('until', new Date(`${until}T23:59:59Z`).toISOString())
      if (forceRefresh) params.set('refresh', 'true')

      const res = await apiFetch(
        `/api/repositories/${encodeURIComponent(r.owner)}/${encodeURIComponent(r.name)}/analysis?${params}`,
      )
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || 'Repository analysis failed.')
      const mergedRepo = data.repository ? { ...r, ...data.repository } : r
      setRepo(mergedRepo)
      setAnalysis(data)
      setPage(p)
      setAnalysisStatus('success')

      // Cache default unfiltered page-1 snapshot in memory to avoid redundant API hits on Back/reopen
      if (p === 1 && !query && !author && !since && !until && sort === 'newest') {
        analysisCacheRef.current.set(`${mergedRepo.owner}/${mergedRepo.name}`.toLowerCase(), {
          repo: mergedRepo,
          analysis: data,
        })
      }
      if (forceRefresh) {
        setHealthData(null)
        setGraphData(null)
      }
    } catch (err) {
      setError(err.message || 'Repository analysis failed.')
      setAnalysisStatus('error')
    }
  }

  async function handleExport(format) {
    if (!displayRepo || exportingFormat) return
    setExportingFormat(format)
    setExportError('')
    if (exportMenuRef.current) exportMenuRef.current.open = false

    const owner = encodeURIComponent(displayRepo.owner)
    const name = encodeURIComponent(displayRepo.name)
    const endpoint =
      format === 'pdf'
        ? `/api/repositories/${owner}/${name}/export/pdf`
        : format === 'json'
          ? `/api/repositories/${owner}/${name}/export/json`
          : `/api/repositories/${owner}/${name}/export/csv?dataset=report`

    try {
      const res = await apiFetch(endpoint)
      if (!res.ok) {
        let msg = `Export ${format.toUpperCase()} failed (HTTP ${res.status}).`
        try {
          const errJson = await res.json()
          if (errJson?.detail) msg = errJson.detail
        } catch {
          const txt = await res.text().catch(() => '')
          if (txt) msg = txt.slice(0, 240)
        }
        throw new Error(msg)
      }
      const blob = await res.blob()
      if (!blob || blob.size === 0) {
        throw new Error(`Received an empty ${format.toUpperCase()} file from the server.`)
      }
      const disp = res.headers.get('Content-Disposition') || ''
      const match = disp.match(/filename="?([^"]+)"?/i)
      const fallbackName = `${displayRepo.owner}-${displayRepo.name}-repotrace-report.${format}`
      const filename = match ? match[1] : fallbackName

      const blobUrl = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = blobUrl
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(blobUrl), 2000)
    } catch (err) {
      setExportError(err.message || `Could not export ${format.toUpperCase()} report.`)
    } finally {
      setExportingFormat('')
    }
  }

  async function openCommit(c) {
    setSelectedCommit(c)
    setDetail(null)
    setDetailLoading(true)
    try {
      const r = await apiFetch(
        `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/commits/${encodeURIComponent(c.sha)}`,
      )
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || 'Could not load commit details.')
      setDetail(d)
    } catch (e) {
      setDetail({ error: e.message })
    } finally {
      setDetailLoading(false)
    }
  }

  async function api(path) {
    const r = await apiFetch(path)
    const d = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(d.detail || 'GitHub request failed.')
    return d
  }

  async function loadFileHistory(path = filePath, p = 1) {
    if (!path || !displayRepo) return
    setFilePath(path)
    setHistoryLoading(true)
    setHistoryError('')
    setFileHistory(null)
    setFileRevision(null)
    setFileCompare(null)
    try {
      const d = await api(
        `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/files/history?path=${encodeURIComponent(path)}&page=${p}&per_page=50`,
      )
      setFileHistory(d)
      setFileHistoryPage(p)
      if (d.items?.length) {
        setFileRefA(d.items[0].sha)
        setFileRefB(d.items[1]?.sha || d.items[0].sha)
      }
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setHistoryLoading(false)
    }
  }

  async function loadFileAtRevision(ref, path = filePath) {
    if (!path || !ref || !displayRepo) return
    setHistoryLoading(true)
    setHistoryError('')
    try {
      setFileRevision(
        await api(
          `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/files/content?path=${encodeURIComponent(path)}&ref=${encodeURIComponent(ref)}`,
        ),
      )
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setHistoryLoading(false)
    }
  }

  async function compareFileRevisions() {
    if (!filePath || !fileRefA || !fileRefB || !displayRepo) return
    setHistoryLoading(true)
    setHistoryError('')
    try {
      setFileCompare(
        await api(
          `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/files/compare?path=${encodeURIComponent(filePath)}&base=${encodeURIComponent(fileRefA)}&head=${encodeURIComponent(fileRefB)}`,
        ),
      )
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setHistoryLoading(false)
    }
  }

  async function loadForks() {
    if (!displayRepo) return
    setForkLoading(true)
    setHistoryError('')
    try {
      setForkData(
        await api(
          `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/fork-divergence?per_page=30`,
        ),
      )
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setForkLoading(false)
    }
  }

  async function loadRefs() {
    if (!displayRepo) return
    setSnapshotLoading(true)
    setHistoryError('')
    try {
      const d = await api(
        `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/refs`,
      )
      setRefsData(d)
      const first = d.branches?.find((x) => x.name === displayRepo.default_branch) || d.branches?.[0]
      setSnapshotRef(first?.sha || '')
      setSnapshotB(d.tags?.[0]?.sha || '')
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setSnapshotLoading(false)
    }
  }

  async function loadSnapshot(ref = snapshotRef) {
    if (!displayRepo || !ref) return
    setSnapshotLoading(true)
    setHistoryError('')
    try {
      setSnapshot(
        await api(
          `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/snapshots/${encodeURIComponent(ref)}`,
        ),
      )
      setSnapshotRef(ref)
    } catch (e) {
      setHistoryError(e.message)
      setSnapshot(null)
    } finally {
      setSnapshotLoading(false)
    }
  }

  async function loadSnapshotByDate() {
    if (!snapshotDate || !displayRepo) return
    setSnapshotLoading(true)
    setHistoryError('')
    try {
      const d = await api(
        `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/snapshot-by-date?date=${encodeURIComponent(snapshotDate)}`,
      )
      if (!d.found) throw new Error(d.message)
      setSnapshotRef(d.sha)
      await loadSnapshot(d.sha)
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setSnapshotLoading(false)
    }
  }

  async function compareSnapshots() {
    if (!snapshotRef || !snapshotB || !displayRepo) return
    setSnapshotLoading(true)
    setHistoryError('')
    try {
      setSnapshotCompare(
        await api(
          `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/snapshot-compare?base=${encodeURIComponent(snapshotRef)}&head=${encodeURIComponent(snapshotB)}`,
        ),
      )
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setSnapshotLoading(false)
    }
  }

  async function loadHealth() {
    if (!displayRepo) return
    setHealthLoading(true)
    setHistoryError('')
    try {
      setHealthData(
        await api(
          `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/health`,
        ),
      )
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setHealthLoading(false)
    }
  }

  async function loadGraph(forceRefresh = false) {
    if (!displayRepo) return
    setGraphLoading(true)
    setHistoryError('')
    try {
      const qs = forceRefresh ? '?limit=40&refresh=true' : '?limit=40'
      setGraphData(
        await api(
          `/api/repositories/${encodeURIComponent(displayRepo.owner)}/${encodeURIComponent(displayRepo.name)}/graph${qs}`,
        ),
      )
    } catch (e) {
      setHistoryError(e.message)
    } finally {
      setGraphLoading(false)
    }
  }

  // Cleaned navigation: AI Repo Explainer and Repo Comparison completely removed
  const nav = [
    ['overview', 'Repository Overview', LayoutDashboard],
    ['commits', 'Commit Explorer', GitCommitHorizontal],
    ['contributors', 'Contributor Analytics', Users],
    ['dna', 'Repository DNA', Dna],
    ['evolution', 'File Evolution', History],
    ['forks', 'Fork Divergence', GitMerge],
    ['timemachine', 'Repo Time Machine', Clock3],
    ['health', 'Repo Health', Activity],
    ['graph', 'Core Relationship Graph', GitBranch],
  ]

  const metrics = analysis?.metrics || {}
  const commits = analysis?.commits?.items || []
  const contributors = analysis?.contributors?.items || []
  const languageRows = useMemo(
    () => Object.entries(metrics.languages || {}).sort((a, b) => b[1] - a[1]),
    [analysis],
  )
  const treeRows = useMemo(() => {
    const entries = analysis?.tree?.entries || []
    const root = { name: '', children: {}, type: 'tree' }
    for (const item of entries) {
      const parts = item.path.split('/')
      let node = root
      parts.forEach((part, i) => {
        node.children[part] ??= {
          name: part,
          type: i === parts.length - 1 ? item.type : 'tree',
          path: parts.slice(0, i + 1).join('/'),
          size: item.size,
          children: {},
        }
        node = node.children[part]
      })
    }
    return root
  }, [analysis])

  function TreeNode({ node, depth = 0 }) {
    return Object.values(node.children || {})
      .sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type === 'tree' ? -1 : 1))
      .map((child) => (
        <div key={child.path} className="tree-node" style={{ paddingLeft: depth * 17 }}>
          <button
            type="button"
            className="tree-line"
            onClick={() => child.type === 'tree' && setTreeOpen((v) => ({ ...v, [child.path]: !v[child.path] }))}
          >
            {child.type === 'tree' ? (
              treeOpen[child.path] ? (
                <ChevronDown size={13} />
              ) : (
                <ChevronRight size={13} />
              )
            ) : (
              <span className="tree-spacer" />
            )}
            {child.type === 'tree' ? <Folder size={14} /> : <FileCode2 size={13} />}
            <span>{child.name}</span>
            {child.type === 'blob' && <small>{fmt(child.size)} B</small>}
          </button>
          {child.type === 'tree' && treeOpen[child.path] && <TreeNode node={child} depth={depth + 1} />}
        </div>
      ))
  }

  function Stat({ label, value, icon: Icon, sub, title }) {
    return (
      <div className="stat-card" title={title}>
        <div className="stat-label">
          {Icon && <Icon size={13} />} {label}
        </div>
        <strong>{value}</strong>
        {sub && <small>{sub}</small>}
      </div>
    )
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <a
          className="brand"
          href="#home"
          onClick={(e) => {
            e.preventDefault()
            goBackToLanding()
          }}
        >
          <span className="brand-mark">
            <GitBranch size={17} />
          </span>
          <span className="brand-name">RepoTrace</span>
          <span className="brand-divider" />
          <span className="brand-caption">REPOSITORY INTELLIGENCE</span>
        </a>

        <div className="top-right">
          {displayRepo && (
            <button
              type="button"
              className="top-link back-control"
              onClick={goBackToLanding}
              title="Return to landing page to analyze another repository"
            >
              ← Back
            </button>
          )}

          <button
            type="button"
            className={`top-link saved-control ${showSaved ? 'is-open' : ''}`}
            onClick={() => {
              refreshSaved()
              setShowSaved((x) => !x)
              setShowSettings(false)
            }}
          >
            <Bookmark size={14} fill={savedItems.length > 0 ? 'currentColor' : 'none'} /> Saved repos
            {savedItems.length > 0 && <span className="saved-badge">{savedItems.length}</span>}
          </button>

          {displayRepo && (
            <button
              type="button"
              className={`top-link save-control ${isCurrentSaved ? 'is-saved' : ''}`}
              onClick={toggleSaveCurrent}
              disabled={savePending}
              aria-pressed={isCurrentSaved}
              title={isCurrentSaved ? 'Remove from saved repositories' : 'Save repository'}
            >
              <Bookmark
                size={14}
                fill={isCurrentSaved ? 'currentColor' : 'none'}
                strokeWidth={2}
              />
              {savePending ? 'Updating…' : isCurrentSaved ? 'Saved' : 'Save repository'}
            </button>
          )}

          <button
            type="button"
            className="theme-toggle"
            aria-label="Toggle theme"
            title="Toggle theme"
            onClick={toggleTheme}
          >
            {(settings.theme || 'dark') === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
          </button>

          {displayRepo && (
            <details className="export-menu" ref={exportMenuRef}>
              <summary>
                {exportingFormat ? <LoaderCircle className="spin" size={13} /> : <Download size={13} />}
                {exportingFormat ? `Exporting ${exportingFormat.toUpperCase()}…` : 'Export'}
                <ChevronDown size={12} />
              </summary>
              <div className="export-options">
                <button type="button" disabled={Boolean(exportingFormat)} onClick={() => handleExport('pdf')}>
                  Export PDF Report
                </button>
                <button type="button" disabled={Boolean(exportingFormat)} onClick={() => handleExport('json')}>
                  Export JSON Report
                </button>
                <button type="button" disabled={Boolean(exportingFormat)} onClick={() => handleExport('csv')}>
                  Export CSV Report
                </button>
              </div>
            </details>
          )}

          <a className="top-link github-control" href="https://github.com" target="_blank" rel="noreferrer">
            <GitBranch size={13} /> GitHub <ArrowUpRight size={12} />
          </a>
        </div>
      </header>

      {saveNotice && (
        <div className="toast-banner success">
          <CheckCircle2 size={14} /> {saveNotice}
          <button type="button" onClick={() => setSaveNotice('')}>
            <X size={13} />
          </button>
        </div>
      )}

      {exportError && (
        <div className="toast-banner error">
          <AlertCircle size={14} /> {exportError}
          <button type="button" onClick={() => setExportError('')}>
            <X size={13} />
          </button>
        </div>
      )}

      {showSaved && (
        <section className="phase6-panel">
          <div className="panel-head">
            <h3>Saved repositories</h3>
            <button type="button" className="small-action" onClick={() => setShowSaved(false)}>
              Close
            </button>
          </div>
          {savedItems.length ? (
            savedItems.map((x) => (
              <div className="saved-row" key={x.full_name}>
                <div>
                  <b>{x.full_name}</b>
                  <small>
                    Status: {x.status || 'not analyzed'} · Last analyzed:{' '}
                    {x.last_analyzed_at ? formatUtcDate(x.last_analyzed_at) : 'Never'}
                  </small>
                </div>
                <button type="button" className="small-action" onClick={() => reopenSaved(x.owner, x.name)}>
                  Open
                </button>
                <button
                  type="button"
                  className="small-action"
                  onClick={async () => {
                    const r = await apiFetch(`/api/saved-repositories/${encodeURIComponent(x.owner)}/${encodeURIComponent(x.name)}/history`)
                    const d = await r.json().catch(() => ({}))
                    setSavedHistory(d.items || [])
                    setSavedHistoryName(x.full_name)
                  }}
                >
                  History
                </button>
                <button
                  type="button"
                  className="small-action"
                  onClick={async () => {
                    const r = await apiFetch(`/api/saved-repositories/${encodeURIComponent(x.owner)}/${encodeURIComponent(x.name)}/reanalyze`, {
                      method: 'POST',
                    })
                    const d = await r.json().catch(() => ({}))
                    if (!r.ok) setError(d.detail || 'Re-analysis failed.')
                    refreshSaved()
                  }}
                >
                  Re-analyze
                </button>
                <button type="button" className="small-action" onClick={() => removeSaved(x.owner, x.name)}>
                  Remove
                </button>
              </div>
            ))
          ) : (
            <p className="muted-note">No repositories saved yet. Open a repository and click Save repository.</p>
          )}
          {savedHistory && (
            <div className="saved-history">
              <b>Analysis history · {savedHistoryName}</b>
              {savedHistory.length ? (
                savedHistory
                  .slice()
                  .reverse()
                  .map((h) => (
                    <div key={h.id}>
                      <small>
                        {formatUtcDate(h.timestamp)} · {h.status}
                      </small>
                      {h.details?.error && <small>{h.details.error}</small>}
                    </div>
                  ))
              ) : (
                <p className="muted-note">No analysis runs recorded.</p>
              )}
            </div>
          )}
        </section>
      )}

      {showSettings && (
        <section className="phase6-panel">
          <div className="panel-head">
            <h3>Settings</h3>
            <button type="button" className="small-action" onClick={() => setShowSettings(false)}>
              Close
            </button>
          </div>
          <div className="settings-grid">
            <label>
              Theme
              <select value={settings.theme || 'dark'} onChange={(e) => setSettings((x) => ({ ...x, theme: e.target.value }))}>
                <option value="system">System</option>
                <option value="light">Light</option>
                <option value="dark">Dark</option>
              </select>
            </label>
            <label>
              Default dashboard
              <select
                value={settings.default_dashboard || 'overview'}
                onChange={(e) => setSettings((x) => ({ ...x, default_dashboard: e.target.value }))}
              >
                <option value="overview">Overview</option>
                <option value="commits">Commits</option>
                <option value="contributors">Contributors</option>
                <option value="dna">Repository DNA</option>
              </select>
            </label>
            <label>
              Analysis page size
              <input
                type="number"
                min="1"
                max="100"
                value={settings.analysis_per_page || 30}
                onChange={(e) => setSettings((x) => ({ ...x, analysis_per_page: Number(e.target.value) }))}
              />
            </label>
            <label>
              Preferred export
              <select
                value={settings.export_format || 'pdf'}
                onChange={(e) => setSettings((x) => ({ ...x, export_format: e.target.value }))}
              >
                <option value="pdf">PDF</option>
                <option value="csv">CSV</option>
                <option value="json">JSON</option>
              </select>
            </label>
          </div>
          <button type="button" className="apply-button" onClick={saveSettings}>
            Save settings
          </button>
        </section>
      )}

      {!displayRepo ? (
        <>
          <section className="hero">
            <div className="eyebrow">
              <i /> LESS GUESSWORK. MORE CONTEXT.
            </div>
            <h1>
              Every repo has a story.
              <br />
              <span>Start with the big picture.</span>
            </h1>
            <p className="hero-copy">
              Go from a GitHub link to a clearer understanding of the code.
              <br />
              Explore its structure, spot its languages, and find your way in.
            </p>
            <form className="analyze-card" onSubmit={analyze} noValidate>
              <div className="card-topline">
                <span className="section-kicker">↗ &nbsp;START EXPLORING</span>
                <span className="public-pill">
                  <i /> Public repositories
                </span>
              </div>
              <label htmlFor="repo-url">Enter your public GitHub repository URL</label>
              <div className="input-row">
                <GitBranch size={19} />
                <input
                  id="repo-url"
                  type="text"
                  inputMode="url"
                  autoComplete="off"
                  spellCheck="false"
                  placeholder="https://github.com/owner/repository"
                  value={url}
                  onChange={(e) => {
                    setUrl(e.target.value)
                    if (status === 'error') {
                      setStatus('idle')
                      setError('')
                    }
                  }}
                  required
                />
                <button
                  type="button"
                  className="paste-shortcut"
                  title="Paste repository URL"
                  onClick={async () => {
                    try {
                      const value = await navigator.clipboard.readText()
                      if (value) {
                        setUrl(value.trim())
                        setError('')
                        setStatus('idle')
                      }
                    } catch {
                      setError('Clipboard access is unavailable. Paste the URL directly into the field.')
                      setStatus('error')
                    }
                  }}
                >
                  ⌘V
                </button>
                <button type="submit" className="analyze-button" disabled={status === 'loading'}>
                  {status === 'loading' ? (
                    <>
                      <LoaderCircle className="spin" size={14} /> Checking
                    </>
                  ) : (
                    <>
                      Analyze <ArrowRight size={15} />
                    </>
                  )}
                </button>
              </div>
              <div className="input-foot">
                <span>
                  <ShieldCheck size={12} /> No sign-in needed. Your code stays as it is.
                </span>
                <span>READ-ONLY</span>
              </div>
              {status === 'loading' && (
                <div className="feedback loading">
                  <LoaderCircle className="spin" size={15} /> Validating repository and preparing analysis…
                </div>
              )}
              {status === 'error' && error && (
                <div className="feedback error" role="alert">
                  <AlertCircle size={15} /> {error}
                </div>
              )}
            </form>
            <div className="trust-line">
              <ShieldCheck size={12} /> Read-only access. Real repository data. No code changes.
            </div>
          </section>

          <section className="intro-section">
            <div className="section-overline">
              <span>FROM LINK TO UNDERSTANDING</span>
              <span>01 — 03</span>
            </div>
            <h2>A better place to begin.</h2>
            <div className="feature-grid">
              <article className="feature-card">
                <Search />
                <h3>One link. Clear context.</h3>
                <p>Validate a public GitHub repository and bring its essentials into focus.</p>
              </article>
              <article className="feature-card">
                <FolderTree />
                <h3>See how it fits together.</h3>
                <p>Explore files, directories, languages, commits, contributors, and architecture graphs.</p>
              </article>
              <article className="feature-card">
                <Code2 />
                <h3>Find your starting point.</h3>
                <p>Understand the project's composition with Repository DNA and structured reports.</p>
              </article>
            </div>
          </section>
        </>
      ) : (
        <div className="workspace">
          <aside className="sidebar">
            <div className="side-label">WORKSPACE</div>
            <div className="repo-mini">
              <div className="repo-avatar">
                <GitBranch size={18} />
              </div>
              <div>
                <b>{displayRepo.name}</b>
                <small>{displayRepo.owner}</small>
              </div>
            </div>
            <div className="side-label nav-label">REPOSITORY MODULES</div>
            <nav className="side-nav">
              {nav.map(([id, label, Icon]) => (
                <button
                  type="button"
                  key={id}
                  className={tab === id ? 'active' : ''}
                  onClick={() => {
                    setTab(id)
                    setSelectedCommit(null)
                    if (id === 'forks' && !forkData) loadForks()
                    if (id === 'timemachine' && !refsData) loadRefs()
                    if (id === 'health' && !healthData) loadHealth()
                    if (id === 'graph' && !graphData) loadGraph(false)
                  }}
                >
                  <Icon size={16} />
                  {label}
                  {tab === id && <span />}
                </button>
              ))}
            </nav>
            <div className="sidebar-bottom">
              <span className="live-dot" /> ANALYSIS READY <small>Read-only · Public repository</small>
            </div>
          </aside>

          <section className="main-content">
            {/* Issue 9: Repository Overview Hero & KPI cards strictly restricted to Repo Overview tab */}
            {tab === 'overview' && (
              <>
                <div className="repo-heading">
                  <div>
                    <div className="breadcrumb">
                      REPOSITORIES <ChevronRight size={11} /> {displayRepo.owner.toUpperCase()}
                    </div>
                    <h1>{displayRepo.name}</h1>
                    <p>{displayRepo.description || 'No repository description provided.'}</p>
                    <div className="repo-links">
                      <a href={displayRepo.html_url} target="_blank" rel="noreferrer">
                        <GitBranch size={13} /> View on GitHub <ExternalLink size={11} />
                      </a>
                      <span className="visibility">{displayRepo.visibility || 'public'}</span>
                      <span className="branch">
                        <GitBranch size={12} />
                        {displayRepo.default_branch || '—'}
                      </span>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="outline-button"
                    onClick={() => loadAnalysis(displayRepo, 1, true)}
                    disabled={analysisStatus === 'loading'}
                  >
                    <RefreshCw size={13} className={analysisStatus === 'loading' ? 'spin' : ''} /> Refresh analysis
                  </button>
                </div>

                <div className="repo-stats">
                  <Stat label="STARS" value={fmt(displayRepo.stars)} icon={Star} />
                  <Stat label="FORKS" value={fmt(displayRepo.forks)} icon={GitFork} />
                  <Stat label="WATCHERS" value={fmt(displayRepo.watchers)} icon={Eye} />
                  <Stat label="PRIMARY LANGUAGE" value={displayRepo.language || '—'} icon={Code2} />
                  <Stat
                    label="CREATED"
                    value={formatUtcDate(displayRepo.created_at)}
                    icon={CalendarDays}
                    title={formatTimestampTooltip(displayRepo.created_at)}
                  />
                  <Stat
                    label="LAST UPDATED"
                    value={formatUtcDate(displayRepo.updated_at)}
                    icon={Clock3}
                    title={formatTimestampTooltip(displayRepo.updated_at)}
                  />
                </div>
              </>
            )}

            {analysisStatus === 'loading' && (
              <div className="analysis-loading">
                <LoaderCircle className="spin" size={20} />
                <div>
                  <b>Mapping repository intelligence</b>
                  <span>Collecting GitHub metadata, commits, contributors and file structure…</span>
                </div>
              </div>
            )}

            {analysisStatus === 'error' && (
              <div className="feedback error" role="alert">
                <AlertCircle size={15} /> {error}
                <button type="button" className="small-action" onClick={() => loadAnalysis(displayRepo, 1, false)}>
                  Retry
                </button>
              </div>
            )}

            {analysisStatus === 'success' && (
              <>
                {tab === 'overview' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">01 / REPOSITORY SNAPSHOT</span>
                        <h2>Overview</h2>
                      </div>
                      <span className="source-note">GitHub metrics · local analysis</span>
                    </div>

                    <div className="overview-grid">
                      <div className="panel language-panel">
                        <div className="panel-head">
                          <h3>Language distribution</h3>
                          <span>GitHub-reported bytes</span>
                        </div>
                        {languageRows.length ? (
                          <>
                            <div className="language-bar">
                              {languageRows.map(([lang, val]) => (
                                <i
                                  key={lang}
                                  style={{
                                    width: `${pct(val, languageRows.reduce((s, x) => s + x[1], 0))}%`,
                                  }}
                                  title={lang}
                                />
                              ))}
                            </div>
                            <div className="language-list">
                              {languageRows.slice(0, 7).map(([lang, val], i) => (
                                <div key={lang}>
                                  <span>
                                    <i className={`legend l${i % 6}`} />
                                    {lang}
                                  </span>
                                  <b>{pct(val, languageRows.reduce((s, x) => s + x[1], 0))}%</b>
                                </div>
                              ))}
                            </div>
                          </>
                        ) : (
                          <div className="empty">No language statistics available.</div>
                        )}
                      </div>

                      <div className="panel local-panel">
                        <div className="panel-head">
                          <h3>Locally analyzed</h3>
                          <span>Git tree snapshot</span>
                        </div>
                        <div className="local-numbers">
                          <div>
                            <strong>{fmt(metrics.file_count)}</strong>
                            <small>Files</small>
                          </div>
                          <div>
                            <strong>{fmt(metrics.directory_count)}</strong>
                            <small>Directories</small>
                          </div>
                          <div>
                            <strong>{fmt(commits.length)}</strong>
                            <small>Commits on page</small>
                          </div>
                          <div>
                            <strong>{fmt(contributors.length)}</strong>
                            <small>Contributors returned</small>
                          </div>
                        </div>
                        <p className="muted-note">
                          {metrics.tree_truncated
                            ? 'GitHub marked this recursive tree as truncated; counts may be incomplete.'
                            : 'Counts are calculated from the GitHub recursive tree response.'}
                        </p>
                      </div>
                    </div>

                    <div className="overview-grid lower-grid">
                      <div className="panel">
                        <div className="panel-head">
                          <h3>Recent commit activity</h3>
                          <button type="button" onClick={() => setTab('commits')}>
                            Explore all <ArrowUpRight size={12} />
                          </button>
                        </div>
                        {commits.length ? (
                          commits.slice(0, 5).map((c) => (
                            <button
                              type="button"
                              className="commit-row"
                              key={c.sha}
                              onClick={() => {
                                setTab('commits')
                                openCommit(c)
                              }}
                            >
                              <span className="commit-dot" />
                              <span className="commit-copy">
                                <b>{c.message}</b>
                                <small>
                                  {c.author} · {formatUtcDate(c.date)}
                                </small>
                              </span>
                              <code>{c.short_sha}</code>
                            </button>
                          ))
                        ) : (
                          <div className="empty">No commits available on this branch.</div>
                        )}
                      </div>

                      <div className="panel">
                        <div className="panel-head">
                          <h3>README summary</h3>
                          <FileText size={14} />
                        </div>
                        {metrics.readme_available ? (
                          <div className="readme-callout">
                            <p className="readme-summary">
                              {metrics.readme_summary || 'README found, but no summary text could be extracted.'}
                            </p>
                          </div>
                        ) : (
                          <div className="readme-callout empty">No README file was available through the GitHub API.</div>
                        )}
                        <div className="meta-pairs">
                          <span>Default branch</span>
                          <b>{displayRepo.default_branch || '—'}</b>
                          <span>Visibility</span>
                          <b>{displayRepo.visibility || 'public'}</b>
                          <span>Open issues</span>
                          <b>{fmt(displayRepo.open_issues)}</b>
                        </div>
                      </div>
                    </div>
                  </>
                )}

                {tab === 'commits' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">02 / VERSION HISTORY</span>
                        <h2>Commit Explorer</h2>
                        <p>Explore commit messages, authors and change details.</p>
                      </div>
                      <span className="source-note">GitHub commit API</span>
                    </div>
                    <div className="filter-bar">
                      <div className="search-box">
                        <Search size={14} />
                        <input
                          placeholder="Search message, hash or author"
                          value={query}
                          onChange={(e) => setQuery(e.target.value)}
                          onKeyDown={(e) => e.key === 'Enter' && loadAnalysis(displayRepo, 1)}
                        />
                      </div>
                      <select
                        value={author}
                        onChange={(e) => {
                          setAuthor(e.target.value)
                          setTimeout(() => loadAnalysis(displayRepo, 1), 0)
                        }}
                      >
                        <option value="">All authors</option>
                        {contributors.map((c) => (
                          <option key={c.username} value={c.username}>
                            {c.username}
                          </option>
                        ))}
                      </select>
                      <input aria-label="Since" type="date" value={since} onChange={(e) => setSince(e.target.value)} />
                      <input aria-label="Until" type="date" value={until} onChange={(e) => setUntil(e.target.value)} />
                      <select
                        value={sort}
                        onChange={(e) => {
                          setSort(e.target.value)
                          setTimeout(() => loadAnalysis(displayRepo, 1), 0)
                        }}
                      >
                        <option value="newest">Newest first</option>
                        <option value="oldest">Oldest first</option>
                      </select>
                      <button type="button" className="apply-button" onClick={() => loadAnalysis(displayRepo, 1)}>
                        Apply
                      </button>
                    </div>
                    <div className="panel commit-panel">
                      <div className="panel-head">
                        <h3>Commit history</h3>
                        <span>{commits.length} results on this page</span>
                      </div>
                      {commits.length ? (
                        commits.map((c) => (
                          <button
                            type="button"
                            className={`commit-item ${selectedCommit?.sha === c.sha ? 'selected' : ''}`}
                            key={c.sha}
                            onClick={() => openCommit(c)}
                          >
                            <div className="commit-icon">
                              <GitCommitHorizontal size={15} />
                            </div>
                            <div className="commit-copy">
                              <b>{c.message}</b>
                              <small>
                                {c.author} {c.username ? `(@${c.username})` : ''} · {formatUtcDate(c.date)}
                              </small>
                            </div>
                            <code>{c.short_sha}</code>
                            <ChevronRight size={14} />
                          </button>
                        ))
                      ) : (
                        <div className="empty">No commits matched these filters.</div>
                      )}
                      <div className="pagination">
                        <button type="button" disabled={page <= 1} onClick={() => loadAnalysis(displayRepo, page - 1)}>
                          Previous
                        </button>
                        <span>Page {page}</span>
                        <button
                          type="button"
                          disabled={!analysis.commits.has_more}
                          onClick={() => loadAnalysis(displayRepo, page + 1)}
                        >
                          Next
                        </button>
                      </div>
                    </div>
                    {selectedCommit && (
                      <div className="panel detail-panel">
                        <div className="panel-head">
                          <div>
                            <span className="kicker">COMMIT DETAIL</span>
                            <h3>
                              {selectedCommit.short_sha} · {selectedCommit.message}
                            </h3>
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedCommit(null)
                              setDetail(null)
                            }}
                          >
                            <X size={16} />
                          </button>
                        </div>
                        {detailLoading ? (
                          <div className="empty">
                            <LoaderCircle className="spin" /> Loading commit details…
                          </div>
                        ) : detail?.error ? (
                          <div className="empty">{detail.error}</div>
                        ) : (
                          detail && (
                            <>
                              <p className="detail-message">{detail.message}</p>
                              <div className="detail-stats">
                                <b>+{fmt(detail.stats?.additions)}</b>
                                <b>−{fmt(detail.stats?.deletions)}</b>
                                <span>{fmt(detail.stats?.total)} changes</span>
                                <span>{detail.files?.length || 0} files changed</span>
                              </div>
                              {detail.files?.length ? (
                                detail.files.map((f) => (
                                  <div className="diff-file" key={f.filename}>
                                    <div className="diff-head">
                                      <b>{f.filename}</b>
                                      <span>
                                        +{f.additions} / −{f.deletions}
                                      </span>
                                    </div>
                                    <pre>{f.patch || 'Diff unavailable for this file (binary, large, or omitted by GitHub).'}</pre>
                                  </div>
                                ))
                              ) : (
                                <div className="empty">No file-level diff is available for this commit.</div>
                              )}
                              <a className="github-detail" href={detail.html_url} target="_blank" rel="noreferrer">
                                Open full commit on GitHub <ExternalLink size={12} />
                              </a>
                            </>
                          )
                        )}
                      </div>
                    )}
                  </>
                )}

                {tab === 'contributors' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">03 / PEOPLE BEHIND THE CODE</span>
                        <h2>Contributor Analytics</h2>
                        <p>Commit activity is one signal—not a complete measure of contribution.</p>
                      </div>
                      <span className="source-note">GitHub contributor endpoint</span>
                    </div>
                    <div className="contributor-summary">
                      <div>
                        <strong>{fmt(contributors.length)}</strong>
                        <span>Contributors returned</span>
                      </div>
                      <p>
                        Ranked by GitHub's contribution count. Additions, deletions and file-level impact are not inferred
                        from commit counts.
                      </p>
                    </div>
                    <div className="panel contributor-panel">
                      {contributors.length ? (
                        contributors.map((c, i) => (
                          <div className="contributor-row" key={c.username || i}>
                            <span className="rank">{String(i + 1).padStart(2, '0')}</span>
                            {c.avatar ? (
                              <img src={c.avatar} alt="" />
                            ) : (
                              <div className="avatar-fallback">{(c.username || '?')[0].toUpperCase()}</div>
                            )}
                            <div className="contributor-name">
                              <b>{c.username || 'Anonymous contributor'}</b>
                              <small>
                                {c.type || 'GitHub contributor'}
                                {c.first_contribution
                                  ? ` · Since ${formatUtcDate(new Date(c.first_contribution * 1000).toISOString())}`
                                  : ''}
                                {c.last_contribution
                                  ? ` · Last ${formatUtcDate(new Date(c.last_contribution * 1000).toISOString())}`
                                  : ''}
                              </small>
                            </div>
                            <div className="contrib-meter">
                              <i style={{ width: `${pct(c.commits, contributors[0]?.commits || 1)}%` }} />
                            </div>
                            <strong>{fmt(c.commits)}</strong>
                            <small>
                              commits · {c.additions != null ? `+${fmt(c.additions)} / −${fmt(c.deletions)}` : 'code totals n/a'}
                            </small>
                            {c.url && (
                              <a href={c.url} target="_blank" rel="noreferrer">
                                <ExternalLink size={12} />
                              </a>
                            )}
                          </div>
                        ))
                      ) : (
                        <div className="empty">
                          Contributor statistics are not available yet. GitHub may still be computing them.
                        </div>
                      )}
                    </div>
                    <div className="notice">
                      <Activity size={14} /> GitHub's contributor endpoint may omit anonymous contributors and can be
                      temporarily empty while statistics are being computed.
                    </div>
                  </>
                )}

                {tab === 'dna' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">04 / PROJECT COMPOSITION</span>
                        <h2>Repository DNA</h2>
                        <p>A structural snapshot of the default branch.</p>
                      </div>
                      <span className="source-note">Git tree + languages API</span>
                    </div>
                    <div className="dna-grid">
                      <div className="panel">
                        <div className="panel-head">
                          <h3>Repository structure</h3>
                          <span>
                            {fmt(metrics.file_count)} files · {fmt(metrics.directory_count)} directories
                          </span>
                        </div>
                        <div className="tree-explorer">
                          <TreeNode node={treeRows} />
                        </div>
                        {analysis.tree.truncated && (
                          <div className="notice">GitHub truncated this tree response. The displayed structure is partial.</div>
                        )}
                      </div>
                      <div className="dna-side">
                        <div className="panel">
                          <div className="panel-head">
                            <h3>File types</h3>
                            <span>Locally counted</span>
                          </div>
                          {Object.entries(metrics.file_types || {})
                            .sort((a, b) => b[1] - a[1])
                            .slice(0, 10)
                            .map(([ext, count]) => (
                              <div className="bar-row" key={ext}>
                                <span>.{ext}</span>
                                <div>
                                  <i style={{ width: `${pct(count, metrics.file_count)}%` }} />
                                </div>
                                <b>{count}</b>
                              </div>
                            ))}
                        </div>
                        <div className="panel">
                          <div className="panel-head">
                            <h3>Largest files</h3>
                            <span>By Git blob size</span>
                          </div>
                          {(metrics.largest_files || []).length ? (
                            metrics.largest_files.slice(0, 8).map((f) => (
                              <div className="largest-row" key={f.path}>
                                <span>{f.path}</span>
                                <b>{(f.size / 1024).toFixed(1)} KB</b>
                              </div>
                            ))
                          ) : (
                            <div className="empty">No file size data.</div>
                          )}
                          <p className="muted-note">
                            Line counts are omitted: this analysis does not download and parse every file.
                          </p>
                        </div>
                      </div>
                    </div>
                  </>
                )}

                {tab === 'evolution' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">05 / FILE-LEVEL HISTORY</span>
                        <h2>File Evolution</h2>
                        <p>Follow a file through actual commits and inspect its content at a revision.</p>
                      </div>
                      <span className="source-note">GitHub path-filtered commit history</span>
                    </div>
                    <div className="panel history-panel">
                      <div className="panel-head">
                        <h3>Select a repository file</h3>
                        <span>{analysis?.tree?.entries?.filter((x) => x.type === 'blob').length || 0} indexed files</span>
                      </div>
                      <div className="history-controls">
                        <select value={filePath} onChange={(e) => loadFileHistory(e.target.value)}>
                          <option value="">Choose a current file…</option>
                          {(analysis?.tree?.entries || [])
                            .filter((x) => x.type === 'blob')
                            .map((x) => (
                              <option key={x.path} value={x.path}>
                                {x.path}
                              </option>
                            ))}
                        </select>
                        <input
                          aria-label="File path"
                          value={filePath}
                          onChange={(e) => setFilePath(e.target.value)}
                          placeholder="Or enter a path, including a deleted/renamed file"
                        />
                        <button type="button" className="apply-button" onClick={() => loadFileHistory(filePath)}>
                          Load history
                        </button>
                      </div>
                      {historyLoading && (
                        <div className="empty">
                          <LoaderCircle className="spin" /> Loading file history…
                        </div>
                      )}
                      {historyError && <div className="feedback error">{historyError}</div>}
                      {fileHistory && (
                        <>
                          <div className="panel-head">
                            <h3>{filePath}</h3>
                            <span>{fileHistory.items.length} history entries</span>
                          </div>
                          {fileHistory.items.length ? (
                            fileHistory.items.map((h) => (
                              <div className="timeline-row" key={h.sha}>
                                <span className="timeline-marker" />
                                <div className="timeline-copy">
                                  <b>{h.message}</b>
                                  <small>
                                    {h.author} · {formatUtcDate(h.date)} · {h.status}
                                    {h.previous_filename ? ` from ${h.previous_filename}` : ''}
                                  </small>
                                  <small>
                                    +{h.additions ?? '—'} / −{h.deletions ?? '—'} · {h.changes ?? '—'} changes
                                  </small>
                                </div>
                                <code>{h.short_sha}</code>
                                <button
                                  type="button"
                                  className="small-action"
                                  onClick={() => {
                                    setFileRefA(h.sha)
                                    loadFileAtRevision(h.sha)
                                  }}
                                >
                                  View revision
                                </button>
                              </div>
                            ))
                          ) : (
                            <div className="empty">No file history found for this path.</div>
                          )}
                          <div className="pagination">
                            <button
                              type="button"
                              disabled={fileHistoryPage <= 1}
                              onClick={() => loadFileHistory(filePath, fileHistoryPage - 1)}
                            >
                              Previous
                            </button>
                            <span>Page {fileHistoryPage}</span>
                            <button
                              type="button"
                              disabled={!fileHistory.has_more}
                              onClick={() => loadFileHistory(filePath, fileHistoryPage + 1)}
                            >
                              Next
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                    {fileRevision && (
                      <div className="panel">
                        <div className="panel-head">
                          <h3>File at {String(fileRevision.ref).slice(0, 7)}</h3>
                          <span>{fileRevision.type}</span>
                        </div>
                        {fileRevision.content !== undefined && fileRevision.content !== null ? (
                          <pre className="code-view">{fileRevision.content}</pre>
                        ) : (
                          <div className="empty">{fileRevision.reason || 'Historical content unavailable.'}</div>
                        )}
                      </div>
                    )}
                    {fileHistory?.items?.length > 1 && (
                      <div className="panel">
                        <div className="panel-head">
                          <h3>Compare two revisions</h3>
                        </div>
                        <div className="history-controls">
                          <select value={fileRefA} onChange={(e) => setFileRefA(e.target.value)}>
                            {fileHistory.items.map((x) => (
                              <option key={x.sha} value={x.sha}>
                                {x.short_sha} · {x.message}
                              </option>
                            ))}
                          </select>
                          <select value={fileRefB} onChange={(e) => setFileRefB(e.target.value)}>
                            {fileHistory.items.map((x) => (
                              <option key={x.sha} value={x.sha}>
                                {x.short_sha} · {x.message}
                              </option>
                            ))}
                          </select>
                          <button type="button" className="apply-button" onClick={compareFileRevisions}>
                            Compare
                          </button>
                        </div>
                        {fileCompare && (
                          <>
                            <div className="notice">
                              {fileCompare.complete ? 'Unified diff from the exact selected revisions.' : fileCompare.note}
                            </div>
                            {fileCompare.diff !== null && (
                              <pre className="code-view">{fileCompare.diff || 'No textual changes between these revisions.'}</pre>
                            )}
                          </>
                        )}
                      </div>
                    )}
                  </>
                )}

                {tab === 'forks' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">06 / SHARED DEVELOPMENT</span>
                        <h2>Fork Divergence</h2>
                        <p>Compare verified forks against this repository's default branch.</p>
                      </div>
                      <button type="button" className="outline-button" onClick={loadForks}>
                        <RefreshCw size={13} /> Refresh forks
                      </button>
                    </div>
                    {forkLoading && (
                      <div className="empty">
                        <LoaderCircle className="spin" /> Checking fork relationships and Git comparisons…
                      </div>
                    )}
                    {historyError && <div className="feedback error">{historyError}</div>}
                    {forkData && (
                      <>
                        <div className="notice">
                          <GitMerge size={14} /> {forkData.note}
                        </div>
                        <div className="panel">
                          {forkData.items.length ? (
                            forkData.items.map((f) => (
                              <div className="fork-row" key={f.full_name}>
                                <div className="fork-main">
                                  <b>{f.full_name}</b>
                                  <small>
                                    Parent: {f.parent || 'not supplied'} ·{' '}
                                    {f.relationship_verified ? 'Verified fork relationship' : 'Relationship not verified'}
                                  </small>
                                </div>
                                {f.comparison ? (
                                  <div className="fork-stats">
                                    <b>↑ {f.comparison.ahead_by} ahead</b>
                                    <b>↓ {f.comparison.behind_by} behind</b>
                                    <small>
                                      {f.comparison.status} · common ancestor{' '}
                                      {f.comparison.merge_base_sha?.slice(0, 7) || 'unavailable'}
                                    </small>
                                  </div>
                                ) : (
                                  <span className="muted-note">{f.error || 'No verified comparison available.'}</span>
                                )}
                                <a href={f.html_url} target="_blank" rel="noreferrer">
                                  <ExternalLink size={13} />
                                </a>
                              </div>
                            ))
                          ) : (
                            <div className="empty">No public forks were returned for this repository.</div>
                          )}
                        </div>
                      </>
                    )}
                  </>
                )}

                {tab === 'timemachine' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">07 / HISTORICAL SNAPSHOTS</span>
                        <h2>Repository Time Machine</h2>
                        <p>Load the exact tree recorded by a commit, branch or tag SHA.</p>
                      </div>
                      <span className="source-note">Git tree objects · cached</span>
                    </div>
                    {snapshotLoading && (
                      <div className="empty">
                        <LoaderCircle className="spin" /> Loading historical snapshot…
                      </div>
                    )}
                    {historyError && <div className="feedback error">{historyError}</div>}
                    <div className="panel">
                      <div className="panel-head">
                        <h3>Choose a revision</h3>
                        <span>Branches and tags · first 100 from GitHub</span>
                      </div>
                      <div className="history-controls">
                        <select value={snapshotRef} onChange={(e) => setSnapshotRef(e.target.value)}>
                          <option value="">Select branch or tag</option>
                          {refsData?.branches?.map((x) => (
                            <option key={`b${x.name}`} value={x.sha}>
                              Branch: {x.name}
                            </option>
                          ))}
                          {refsData?.tags?.map((x) => (
                            <option key={`t${x.name}`} value={x.sha}>
                              Tag: {x.name}
                            </option>
                          ))}
                        </select>
                        <button type="button" className="apply-button" onClick={() => loadSnapshot()}>
                          Load snapshot
                        </button>
                      </div>
                      <div className="history-controls">
                        <input
                          type="date"
                          aria-label="Historical date"
                          value={snapshotDate}
                          onChange={(e) => setSnapshotDate(e.target.value)}
                        />
                        <button type="button" className="apply-button" onClick={loadSnapshotByDate}>
                          Resolve date to commit
                        </button>
                        <input
                          value={snapshotRef}
                          onChange={(e) => setSnapshotRef(e.target.value)}
                          placeholder="Or enter a commit SHA / ref"
                        />
                        <button type="button" className="apply-button" onClick={() => loadSnapshot()}>
                          Load SHA / ref
                        </button>
                      </div>
                      {snapshot && (
                        <>
                          <div className="local-numbers">
                            <div>
                              <strong>{fmt(snapshot.metrics.file_count)}</strong>
                              <small>Files in this revision</small>
                            </div>
                            <div>
                              <strong>{fmt(snapshot.metrics.directory_count)}</strong>
                              <small>Directories</small>
                            </div>
                            <div>
                              <strong>{fmt(Object.keys(snapshot.metrics.file_types || {}).length)}</strong>
                              <small>File types</small>
                            </div>
                          </div>
                          <p className="muted-note">
                            {snapshot.commit?.message || 'Commit metadata unavailable'} ·{' '}
                            {snapshot.commit?.sha?.slice(0, 7) || snapshot.ref}
                          </p>
                          <div className="tree-explorer">
                            {snapshot.tree.entries.slice(0, 500).map((x) => (
                              <button
                                type="button"
                                className="tree-line historical-tree-line"
                                key={x.path}
                                onClick={() => {
                                  if (x.type === 'blob') {
                                    setFilePath(x.path)
                                    loadFileAtRevision(snapshot.ref, x.path)
                                  }
                                }}
                              >
                                <span>{x.type === 'tree' ? '▸' : '·'}</span>
                                <span>{x.path}</span>
                                {x.type === 'blob' && <small>{fmt(x.size)} B · inspect</small>}
                              </button>
                            ))}
                          </div>
                          {snapshot.tree.truncated && (
                            <div className="notice">Historical tree is truncated by GitHub; only returned entries are shown.</div>
                          )}
                        </>
                      )}
                    </div>
                    <div className="panel">
                      <div className="panel-head">
                        <h3>Compare snapshots</h3>
                      </div>
                      <div className="history-controls">
                        <input
                          value={snapshotRef}
                          onChange={(e) => setSnapshotRef(e.target.value)}
                          placeholder="Base commit SHA or ref"
                        />
                        <input
                          value={snapshotB}
                          onChange={(e) => setSnapshotB(e.target.value)}
                          placeholder="Target commit SHA or ref"
                        />
                        <button type="button" className="apply-button" onClick={compareSnapshots}>
                          Compare
                        </button>
                      </div>
                      {snapshotCompare && (
                        <>
                          <div className="notice">
                            {snapshotCompare.note ||
                              `${snapshotCompare.counts.added} added · ${snapshotCompare.counts.removed} removed · ${snapshotCompare.counts.modified} modified`}
                          </div>
                          <div className="compare-grid">
                            <div>
                              <b>Added ({snapshotCompare.added.length})</b>
                              {snapshotCompare.added.slice(0, 100).map((x) => (
                                <small key={x}>+ {x}</small>
                              ))}
                            </div>
                            <div>
                              <b>Removed ({snapshotCompare.removed.length})</b>
                              {snapshotCompare.removed.slice(0, 100).map((x) => (
                                <small key={x}>− {x}</small>
                              ))}
                            </div>
                            <div>
                              <b>Modified ({snapshotCompare.modified.length})</b>
                              {snapshotCompare.modified.slice(0, 100).map((x) => (
                                <small key={x}>~ {x}</small>
                              ))}
                            </div>
                          </div>
                        </>
                      )}
                    </div>
                  </>
                )}

                {tab === 'health' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">08 / MEASURABLE EVIDENCE</span>
                        <h2>Repository Health Insights</h2>
                        <p>A transparent indicator of repository signals, not a quality verdict or abandonment detector.</p>
                      </div>
                      <button type="button" className="outline-button" onClick={loadHealth}>
                        <RefreshCw size={13} /> Refresh evidence
                      </button>
                    </div>
                    {healthLoading && (
                      <div className="empty">
                        <LoaderCircle className="spin" /> Calculating evidence-based indicators…
                      </div>
                    )}
                    {historyError && <div className="feedback error">{historyError}</div>}
                    {healthData && (
                      <>
                        <div className="overview-grid">
                          <div className="panel">
                            <div className="panel-head">
                              <h3>Evidence score</h3>
                              <span>{healthData.available_weight}% of weights available</span>
                            </div>
                            <strong className="health-score">
                              {healthData.score === null ? 'N/A' : `${healthData.score}/100`}
                            </strong>
                            <p className="muted-note">{healthData.method}</p>
                          </div>
                          <div className="panel">
                            <div className="panel-head">
                              <h3>How to interpret</h3>
                            </div>
                            <p>
                              Measured 0 = signal not detected or low under the stated rule. Unavailable = data could not
                              be obtained and is excluded from the weighted mean.
                            </p>
                            <p className="muted-note">
                              Weights are renormalized over available metrics. The commit page and contributor endpoint are
                              bounded samples.
                            </p>
                          </div>
                        </div>
                        <div className="panel">
                          <div className="panel-head">
                            <h3>Metric breakdown</h3>
                            <span>Weight · score · evidence</span>
                          </div>
                          <div className="health-table">
                            {healthData.metrics.map((m) => (
                              <div className="health-row" key={m.key}>
                                <div>
                                  <b>{m.name}</b>
                                  <small>{m.finding}</small>
                                  <small>Evidence: {m.evidence}</small>
                                  <small>Scoring rule: {m.formula}</small>
                                </div>
                                <span>{m.weight}%</span>
                                <b>{m.score === null ? 'N/A' : `${m.score}/100`}</b>
                                <i
                                  className={m.status === 'unavailable' ? 'missing' : ''}
                                  style={{ '--metric': `${m.score || 0}%` }}
                                />
                              </div>
                            ))}
                          </div>
                        </div>
                        <div className="panel">
                          <div className="panel-head">
                            <h3>Evidence-based improvement ideas</h3>
                          </div>
                          {healthData.suggestions.filter(Boolean).length ? (
                            healthData.suggestions.filter(Boolean).map((x) => (
                              <p className="suggestion" key={x.key}>
                                → {x.text}
                              </p>
                            ))
                          ) : (
                            <p className="muted-note">No suggestions triggered by the available checks.</p>
                          )}
                        </div>
                      </>
                    )}
                  </>
                )}

                {tab === 'graph' && (
                  <>
                    <div className="section-title">
                      <div>
                        <span className="kicker">09 / ARCHITECTURE & STATIC SOURCE ANALYSIS</span>
                        <h2>Core Relationship Graph</h2>
                        <p>
                          GitDiagram-style architectural visualization of modules, key files, and verified static import/include
                          connections.
                        </p>
                      </div>
                    </div>
                    {graphLoading && (
                      <div className="empty">
                        <LoaderCircle className="spin" /> Mapping repository architecture and parsing source relationships…
                      </div>
                    )}
                    {historyError && <div className="feedback error">{historyError}</div>}
                    {graphData && !graphLoading && (
                      <GitDiagramGraph
                        graphData={graphData}
                        repo={displayRepo}
                        graphSearch={graphSearch}
                        setGraphSearch={setGraphSearch}
                        graphLanguage={graphLanguage}
                        setGraphLanguage={setGraphLanguage}
                        graphType={graphType}
                        setGraphType={setGraphType}
                        graphSelected={graphSelected}
                        setGraphSelected={setGraphSelected}
                        graphZoom={graphZoom}
                        setGraphZoom={setGraphZoom}
                        onRebuild={() => loadGraph(true)}
                      />
                    )}
                  </>
                )}
              </>
            )}

            <footer className="workspace-footer">
              RepoTrace <span>Data source: GitHub REST API · Read-only analysis</span>
              <span>Analysis status: {analysisStatus === 'success' ? 'Complete' : analysisStatus}</span>
            </footer>
          </section>
        </div>
      )}
    </main>
  )
}

export default App
