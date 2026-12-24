import { Component, type ReactNode } from 'react'
import { morph } from './morph'

/** 그리다 실패한 곳만 걷어 내고 그 자리에 나갈 길을 보인다. 이것이 없으면 React가 화면 전체를 비운다. 까닭은 React가 콘솔에 남긴다. */
export class Guard extends Component<{ children: ReactNode; instead: (again: () => void) => ReactNode }, { broken: boolean }> {
  override state = { broken: false }
  static getDerivedStateFromError = () => ({ broken: true })
  again = () => morph(() => this.setState({ broken: false }))
  override render() { return this.state.broken ? this.props.instead(this.again) : this.props.children }
}
