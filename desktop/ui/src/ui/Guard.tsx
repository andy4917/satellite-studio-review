import { Component, type ReactNode } from 'react'
import { morph } from './morph'

export class Guard extends Component<{ children: ReactNode; instead: (again: () => void) => ReactNode }, { broken: boolean }> {
  override state = { broken: false }
  static getDerivedStateFromError = () => ({ broken: true })
  again = () => morph(() => this.setState({ broken: false }))
  override render() { return this.state.broken ? this.props.instead(this.again) : this.props.children }
}
