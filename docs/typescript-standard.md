# TypeScript standard (dashboard)

The dashboard is 100% TypeScript and must stay type safe. `npm run check` (typecheck, lint, tests) must pass before a PR is merged; CI runs the same command.

## Compiler

`dashboard/tsconfig.app.json` and `tsconfig.node.json` enable `strict` plus:

| Flag | Why |
| --- | --- |
| `noUncheckedIndexedAccess` | `arr[i]` and `record[key]` are `T \| undefined`; handle the missing case |
| `exactOptionalPropertyTypes` | `x?: T` means absent, not `undefined`; write `x?: T \| undefined` if you pass `undefined` on purpose |
| `useUnknownInCatchVariables` | `catch (err)` gives `unknown`; narrow it (use `toMessage` from `src/api.ts`) |
| `noImplicitReturns`, `noImplicitOverride`, `noPropertyAccessFromIndexSignature` | no accidental fall-through, overrides or unchecked dynamic keys |
| `verbatimModuleSyntax`, `isolatedModules`, `erasableSyntaxOnly` | explicit `import type`, no enums/namespaces |
| `noUnusedLocals`, `noUnusedParameters` | no dead code |

Do not loosen a flag to make code compile; fix the code.

## Lint

`eslint.config.ts` uses `typescript-eslint` `strictTypeChecked` and `stylisticTypeChecked`, with `--max-warnings=0`. Notable rules: no `any` (explicit or leaked, e.g. from `res.json()`), no non-null `!` (outside tests), no floating or misused promises, exhaustive `switch`, `import type` for types.

## Rules

1. **No `any`.** Use `unknown` and narrow. No `// @ts-ignore`; `@ts-expect-error` only with a description.
2. **Untyped data enters in one place.** Backend JSON goes through `getJson<T>` in `src/api.ts`, the only cast from `any`. That cast is trusted: there is no runtime validation, so a backend change that breaks the declared shape will not be caught by the compiler. If a shape matters enough to guard, add a type guard or a schema validator at that boundary. Components never call `res.json()` directly. Keep API types in `src/components/types.ts` in sync with the backend models.
3. **Prefer narrowing over casting.** `as` is for boundaries (like the one above) and test fixtures. Never `as unknown as X`.
4. **Model states precisely.** Use string-literal unions (`"critical" | "warning"`), `interface` for object shapes, and `T | null` for values the API can omit. Check with `== null` or `?? ` rather than truthiness when `0` is valid.
5. **Handle async failures.** Every promise is awaited, returned, or marked `void` with its errors handled inside. Failures surface in the UI, never as unhandled rejections.
6. **Type component props explicitly**; export the props interface only if reused.
7. **No `eslint-disable` without a comment explaining why.**

## Tests

Vitest + React Testing Library (jsdom). Tests live next to the code as `*.test.ts(x)`; shared fixtures are in `src/test/`. Test behaviour users see (roles, text), stub `fetch` with `vi.stubGlobal`, and use fake timers for polling. New components and hooks need tests, and bug fixes need a regression test.

```
npm test               # run once
npm run test:watch
npm run test:coverage
npm run check          # typecheck + lint + test (what CI runs)
```
