import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'

import { ModelMenuPanel } from './model-menu-panel'

const { getGlobalModelOptions } = vi.hoisted(() => ({ getGlobalModelOptions: vi.fn() }))
vi.mock('@/hermes', () => ({ getGlobalModelOptions }))

afterEach(cleanup)

it('refreshes the catalog without closing the menu or losing the search', async () => {
  const models = Array.from({ length: 60 }, (_, i) => `example/model-${i}`)
  getGlobalModelOptions.mockImplementation(async (refresh: boolean) => ({
    providers: [{ slug: 'nous', name: 'Nous Portal', models: refresh ? [...models, 'qwen/qwen4-max'] : models }]
  }))
  const queryClient = new QueryClient()
  const onSelectModel = vi.fn()
  render(
    <QueryClientProvider client={queryClient}>
      <DropdownMenu defaultOpen>
        <DropdownMenuTrigger>Models</DropdownMenuTrigger>
        <DropdownMenuContent>
          <ModelMenuPanel onSelectModel={onSelectModel} requestGateway={vi.fn()} />
        </DropdownMenuContent>
      </DropdownMenu>
    </QueryClientProvider>
  )

  const search = screen.getByRole('textbox', { name: 'Search models' }) as HTMLInputElement
  fireEvent.change(search, { target: { value: 'qwen4' } })
  await screen.findByText('No models found')
  fireEvent.click(screen.getByRole('menuitem', { name: 'Refresh models' }))
  await screen.findByRole('menuitem', { name: /Qwen4 Max/ })
  expect(search.value).toBe('qwen4')
  expect(getGlobalModelOptions).toHaveBeenCalledWith(true)
  expect(onSelectModel).not.toHaveBeenCalled()
})
