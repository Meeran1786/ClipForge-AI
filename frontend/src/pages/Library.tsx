import { BrandKit } from '../components/BrandKit'
import { MusicLibrary } from '../components/MusicLibrary'
import { PageHeader, Section } from '../ui'

/** 11.10: the licensed music library, on its own page (it was at the bottom of Settings). */
export function MusicPage() {
  return (
    <>
      <PageHeader title="Music library" subtitle="Tracks you may use, each with a complete licence record. Nothing without one is ever used." />
      <MusicLibrary />
    </>
  )
}

/** 11.10: brand kits, on their own page (they were in Settings). */
export function BrandPage() {
  return (
    <>
      <PageHeader title="Brand kit" subtitle="A creator's look, kept once and picked on any project." />
      <Section title="Brand profiles"><BrandKit /></Section>
    </>
  )
}
