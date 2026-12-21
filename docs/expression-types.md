# What does an expression checker return?

For this compiler, return `Type` from both [get_expression_type](../compile.py#L304) and [check_expression](../type_checker.py#L182). Keep [TypeRef](../ast_nodes.py#L18) for written annotations and diagnostics. A semantic type can still refer to a generic parameter or retain an alias. Computing an expression type, retrieving a recorded result, and stripping aliases are distinct operations.

## Two local experiments

I queried the public checker APIs on equivalent programs. Both had a numeric alias, addition, a generic identity function and a call to it. The following are actual observations from [Go 1.24.3 Info.TypeOf](https://github.com/golang/go/blob/go1.24.3/src/go/types/api.go#L338) and [TypeScript 5.6.3 getTypeAtLocation](https://github.com/microsoft/TypeScript/blob/v5.6.3/src/compiler/checker.ts) with strict checking.

| Expression | Go | TypeScript |
| --- | --- | --- |
| `n + 1` in the alias example | `*types.Alias` for `Number`, underlying `int` | `number` |
| `x` in the generic identity body | `*types.TypeParam` for `T` | `T` |
| `id(42)` at the call site | `*types.Basic` for `int` | literal type `42` |

```go
package demo
type Number = int
func add(n Number) Number { return n + 1 }
func id[T any](x T) T { return x }
var y = id(42)
```

```ts
type Amount = number;
function add(n: Amount): Amount { return n + 1 }
function id<T>(x: T): T { return x }
const y = id(42)
```

These probes show why returning a semantic type does not dictate how aggressively to expand aliases or widen literals.

## Go

Go separates computing an expression’s type from querying it afterward. The compiler’s internal [types2 checker](https://github.com/golang/go/blob/go1.24.3/src/cmd/compile/internal/types2/expr.go#L1270-L1278) fills an [operand](https://github.com/golang/go/blob/go1.24.3/src/cmd/compile/internal/types2/operand.go#L55) with a semantic `Type`, the source expression, its addressing mode, and a constant value when applicable. The public [go/types.Info.TypeOf](https://github.com/golang/go/blob/go1.24.3/src/go/types/api.go#L338) reads recorded results and returns a `Type`, or nil if unavailable.

For `func id[T any](x T) T { return x }`, the type of `x` is a [TypeParam with a constraint](https://github.com/golang/go/blob/go1.24.3/src/cmd/compile/internal/types2/typeparam.go#L22). The checker can record the type arguments and specialized signature of [each use of a generic function](https://github.com/golang/go/blob/go1.24.3/src/cmd/compile/internal/types2/api.go#L232-L244) separately. Even a literal can start with an [untyped type that context later refines](https://github.com/golang/go/blob/go1.24.3/src/cmd/compile/internal/types2/expr.go#L230).

A semantic type can preserve an alias. For `type Number = int`, [Unalias](https://github.com/golang/go/blob/go1.24.3/src/cmd/compile/internal/types2/alias.go#L101) follows the alias to `int`. Go’s [type identity comparison](https://github.com/golang/go/blob/go1.24.3/src/cmd/compile/internal/types2/predicates.go#L251-L255) calls it on both operands. This lets the compiler retain the alias name while avoiding repeated name lookup.

## Rust (rustc 1.90.0)

Both computing and looking up an expression’s type produce a **semantic type**. [`FnCtxt::check_expr`](https://github.com/rust-lang/rust/blob/1.90.0/compiler/rustc_hir_typeck/src/expr.rs#L199-L223) takes a HIR expression and returns `Ty<'tcx>`. The checker [records the type by expression ID](https://github.com/rust-lang/rust/blob/1.90.0/compiler/rustc_hir_typeck/src/expr.rs#L315-L323). Later, [`TypeckResults::expr_ty`](https://github.com/rust-lang/rust/blob/1.90.0/compiler/rustc_middle/src/ty/typeck_results.rs#L349-L384) looks it up, while `expr_ty_adjusted` includes implicit adjustments.

The [compiler guide](https://rustc-dev-guide.rust-lang.org/ty.html) distinguishes source-level `rustc_hir::Ty`, which has a location, from semantic `rustc_middle::ty::Ty`. In `fn id<T>(x: T) -> T { x }`, the body can be checked with the semantic parameter `T` before choosing any particular caller’s type. [`TyKind`](https://github.com/rust-lang/rust/blob/1.90.0/compiler/rustc_type_ir/src/ty_kind.rs#L220-L265) includes separate variants for parameters, inference variables, and aliases. [Alias normalization](https://rustc-dev-guide.rust-lang.org/normalization.html) is a separate operation. For example, knowing `T: Iterator` alone may leave the item type `<T as Iterator>::Item` symbolic.

## TypeScript 5.9.3 source

[checkExpression](https://github.com/microsoft/TypeScript/blob/v5.9.3/src/compiler/checker.ts#L41666-L41683) returns `Type`. [getTypeOfExpression](https://github.com/microsoft/TypeScript/blob/v5.9.3/src/compiler/checker.ts#L41592-L41620) can use a quick result, consult a cache or invoke the checker in type-only mode. This is the closest match to the two functions here. Asking for a type can skip checks on child expressions.

[getTypeFromTypeNode](https://github.com/microsoft/TypeScript/blob/v5.9.3/src/compiler/checker.ts#L20367-L20377) translates written annotations. A [TypeReferenceNode](https://github.com/microsoft/TypeScript/blob/v5.9.3/src/compiler/types.ts#L2245) is syntax. A [TypeReference](https://github.com/microsoft/TypeScript/blob/v5.9.3/src/compiler/types.ts#L6645-L6658) is a semantic object type with a target and possibly deferred type arguments. [Generic alias instantiation](https://github.com/microsoft/TypeScript/blob/v5.9.3/src/compiler/checker.ts#L16951-L16975) substitutes type arguments and caches the resulting type.

## Clang 20.1.8

[Expr::getType](https://github.com/llvm/llvm-project/blob/llvmorg-20.1.8/clang/include/clang/AST/Expr.h#L141-L149) reads an existing `QualType`. [TypeSourceInfo](https://github.com/llvm/llvm-project/blob/llvmorg-20.1.8/clang/include/clang/AST/Type.h#L7901-L7923) also exposes where type syntax was written. Clang preserves typedef spelling and provides [canonical types](https://github.com/llvm/llvm-project/blob/llvmorg-20.1.8/clang/docs/InternalsManual.rst#L1476-L1507) for comparisons.

## Kotlin FIR

In [1.9.24](https://github.com/JetBrains/kotlin/blob/v1.9.24/compiler/fir/tree/gen/org/jetbrains/kotlin/fir/expressions/FirExpression.kt#L18-L24), an expression carried a `FirTypeRef`. Its [resolved form](https://github.com/JetBrains/kotlin/blob/v1.9.24/compiler/fir/tree/gen/org/jetbrains/kotlin/fir/types/FirResolvedTypeRef.kt#L18-L23) carried a semantic `ConeKotlinType` and an optional delegated reference. In [2.2.0](https://github.com/JetBrains/kotlin/blob/v2.2.0/compiler/fir/tree/gen/org/jetbrains/kotlin/fir/expressions/FirExpression.kt#L21-L26), expressions expose a nullable `ConeKotlinType` directly. [Resolved type references](https://github.com/JetBrains/kotlin/blob/v2.2.0/compiler/fir/tree/gen/org/jetbrains/kotlin/fir/types/FirResolvedTypeRef.kt#L21-L27) still exist for annotations. These are storage choices, not evidence about why Kotlin changed them.

## Application here

1. Resolve each written annotation in its declaration scope. Keep its span and spelling for error messages. A cached `TypeRef.resolved` fits this design.
2. Let expression queries and full checks produce the same [semantic Type](../ast_nodes.py#L263). Give the query permission to defer when inference lacks enough information. Always run full checking even when a query produced a cached result.
3. Keep the declaration's generic parameter object when checking a generic body. Substitute it at each use. For a first implementation, expand transparent aliases in [resolve_type_reference](../compiler_tools.py#L8) and keep the original annotation for diagnostics.
4. Before extending [generic inference paths](../pre_compile.py#L6), account for aliases that change structure. For example, a reference to `Vector` has no written type arguments, but its target `List[int]` has one. Traverse the semantic type when extracting the argument.
