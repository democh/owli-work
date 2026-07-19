interface MetaLineProps {
  text: string
  cls?: string
}

export function MetaLine({ text, cls }: MetaLineProps) {
  return <div className={`meta-line ${cls || ''}`}>{text}</div>
}
