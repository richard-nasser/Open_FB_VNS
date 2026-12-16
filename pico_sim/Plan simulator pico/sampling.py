"""Library for writing vectorized sampling procedures.

Requires NumPy 2.5 or newer.

## Basics

Let's jump in with an example:

```python
import numpy as np
import matplotlib.pyplot as plt
import sampling

@sampling.procedure
def unit_quarter_disc_accept_reject():
    done = False
    while not done:
        x = sampling.unif()
        y = sampling.unif()
        done = x**2 + y**2 <= 1
    return x, y

@sampling.procedure
def unit_quarter_disc_trigonometry():
    r = np.sqrt(sampling.unif())
    theta = np.pi / 2 * sampling.unif()
    x = r * np.cos(theta)
    y = r * np.sin(theta)
    return x, y

x_0, y_0 = unit_quarter_disc_accept_reject(num_worlds=1000)
x_1, y_1 = unit_quarter_disc_trigonometry(num_worlds=1000)

plt.scatter(x_0.samples, y_0.samples, alpha=1/4)
plt.scatter(x_1.samples, y_1.samples, alpha=1/4)
plt.gca().set(aspect=1)
```

Key things used in this example:

- `procedure`: Rewrites a function from "one sample at a time" style
  into a style that generates samples in many "worlds" at once. In
  particular, `procedure` supports `if`/`elif`/`else` and `while`
  control flow, where different worlds can take different branches.

- `unif`: Samples a unit uniform random number in each world, stored
  in a `Value` object (see below).

- `Value`: Container storing one [`numpy.ndarray`][numpy.ndarray] per world
  (though implemented as one big array for efficiency). It supports
  many of the usual NumPy operations: arithmetic/math/matrix functions
  (i.e. most [`numpy.ufunc`][numpy.ufunc]s), stack/concatenate,
  sum/prod/min/max/mean, etc. You can mix `Value` objects and ordinary
  scalars or [`numpy.ndarray`][numpy.ndarray]s in one operation, and the
  library will "do the right thing" by treating the ordinary object as
  "the same value in every world".

## Setting `num_worlds` and `seed`

The library has two slightly magic arguments used in many functions:

- `num_worlds` (required): Sets the number of samples generated.

- `seed` (optional): Sets the seed to pass to NumPy's underlying RNG.
  This gets passed straight to
  [`numpy.random.default_rng`][numpy.random.default_rng], which means
  you can even pass in an object implementing a custom RNG.

The slight magic is that once you set these arguments, they are
"automatically passed down" into other calls to `unif` and any
function decorated with `procedure` (and a few others that you
probably don't need to worry about). However, they should be set *only
once* in any chain of function calls. This means that in most code you
write, you shouldn't pass in `num_worlds` or `seed` arguments at all.
Instead, pass them in only at the very top level when you want to
actually generate the samples.

The library provides another way to set `num_worlds` and `seed`: using
a `Context` in a `with` statement. If you do this, then you don't need
to pass in `num_worlds` and `seed` to individual function calls at
all. See the documentation of `Context` for details.

## The `procedure` decorator

You should keep functions decorated with `procedure` simple. The only
things that can happen differently in different worlds are:

- Most math operations and many NumPy array operations.

- Control flow with `while` and `if`/`elif`/`else`, including the
  expression form `x if check else y`. You can even use `return` in
  `if`/`elif`/`else` as long as you `return` in every branch.

- Boolean operations `and`/`or`/`not`, including the implicit `and` in
  comparison chains like `x < y < z`. In particular, `and` and `or` do
  their usual short-circuiting, meaning they don't evaluate their
  right-hand side unless needed.

In particular, `for` loops do *not* happen differently in different
worlds. So you can use `for i in range(10)` to do something 10 times
in all worlds, but if you want something to happen a different number
of times in each world, use a `while` loop instead.

If you prefer to steer clear of `procedure`'s magic, you can directly
use the `if_then_else` and `while_loop` functions, which are what
`procedure` uses under the hood. But we expect `procedure` applied to
relatively simple functions to suffice for all assignments that use
this library.


[numpy.ndarray]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.html#numpy.ndarray
[numpy.random.default_rng]: https://numpy.org/doc/stable/reference/random/generator.html#numpy.random.default_rng
[numpy.ufunc]: https://numpy.org/doc/stable/reference/generated/numpy.ufunc.html#numpy.ufunc
"""

import ast
import functools
import re
import textwrap
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextvars import ContextVar
import inspect
import operator
from types import CellType, CodeType, FunctionType, SimpleNamespace
from typing import Any, NamedTuple, Self

import numpy as np


__version__ = '2026.09.09'

__all__ = [
    'procedure',
    'unif',
    'Value',
    'if_then_else',
    'while_loop',
    'iter_samples',
    'Context',
]


class _Domain:
    """Tracks a possibly narrowed set of world positions."""

    def __init__(
        self,
        size: int,
        parent: Self | None = None,
        mask: Any = None,
    ) -> None:
        self.size = int(size)
        self.parent = parent
        if parent is None:
            self.mask = None
            return

        selected = np.array(mask, dtype=bool, copy=True)
        selected.flags.writeable = False
        self.mask = selected

    def same_as(self, other: Self) -> bool:
        return self is other or (
            self.parent is None
            and other.parent is None
            and self.size == other.size
        )

    def child(self, mask: Any) -> Self:
        selected = np.asarray(mask, dtype=bool)
        if selected.shape != (self.size,):
            raise ValueError("a child-domain mask must match its parent")
        if np.all(selected):
            return self
        return type(self)(np.count_nonzero(selected), self, selected)

    def is_ancestor_of(self, other: Self) -> bool:
        while not self.same_as(other):
            if other.parent is None:
                return False
            other = other.parent
        return True

    def selector_from(self, ancestor: Self) -> Any:
        masks = []
        domain = self
        while not domain.same_as(ancestor):
            if domain.parent is None:
                raise ValueError("sampling values describe incompatible worlds")
            masks.append(domain.mask)
            domain = domain.parent
        if not masks:
            return slice(None)
        if len(masks) == 1:
            return masks[0]
        positions = np.flatnonzero(masks.pop())
        for mask in reversed(masks):
            positions = positions[mask]
        return positions

    def world_indices(self) -> np.ndarray:
        root = self
        while root.parent is not None:
            root = root.parent
        return np.arange(root.size)[self.selector_from(root)]


def _normalize_axis(axis: Any, ndim: int, *, inserting: bool = False) -> int:
    return np.lib.array_utils.normalize_axis_index(axis, ndim + inserting)


def _normalize_axes(axis: Any, ndim: int) -> Any:
    if axis is None:
        return tuple(range(ndim))
    if isinstance(axis, tuple):
        return np.lib.array_utils.normalize_axis_tuple(axis, ndim)
    return _normalize_axis(axis, ndim)


def _flatten_event_axes(array: np.ndarray) -> np.ndarray:
    event_size = int(np.prod(array.shape[:-1], dtype=int))
    return array.reshape((event_size, array.shape[-1]))


def _broadcast_worlds(value: Any, worlds: int) -> np.ndarray:
    array = np.asarray(value)
    return np.broadcast_to(array[..., np.newaxis], array.shape + (worlds,))


def _array_operand(item: Any) -> Any:
    # Stack sampled sequences before NumPy makes object arrays of them.
    if isinstance(item, (tuple, list)):
        children = [_array_operand(child) for child in item]
        if any(isinstance(child, Value) for child in children):
            return np.stack(children)
    return item


def _prepare_accumulation(
    array: np.ndarray,
    axis: Any,
) -> tuple[np.ndarray, int]:
    if axis is None:
        return _flatten_event_axes(array), 0
    return array, _normalize_axis(axis, array.ndim - 1)


def _expose_core_axes(array: np.ndarray, core_ndim: int) -> np.ndarray:
    """Move worlds immediately before an operation's trailing core axes."""

    event_ndim = array.ndim - 1
    if event_ndim < core_ndim:
        raise ValueError(
            f"operation requires at least {core_ndim} event dimensions; "
            f"got {event_ndim}"
        )
    return np.moveaxis(array, -1, -(core_ndim + 1))


class _CoreSpec(NamedTuple):
    operands: dict[str, int]
    axis: str | None = None
    output_axis: bool = False


@functools.cache
def _signature(function: Callable[..., Any]) -> inspect.Signature:
    if isinstance(function, np.ufunc):
        # Ufuncs expose their input count, but not an inspectable signature.
        return inspect.Signature([
            *(inspect.Parameter(f'x{i + 1}', inspect.Parameter.POSITIONAL_ONLY)
              for i in range(function.nin)),
            inspect.Parameter('kwargs', inspect.Parameter.VAR_KEYWORD),
        ])
    return inspect.signature(function)


@functools.cache
def _gufunc_spec(ufunc: np.ufunc) -> _CoreSpec:
    if '?' in ufunc.signature and ufunc is not np.matmul:
        raise TypeError("unsupported generalized ufunc")
    inputs = ufunc.signature.split('->', maxsplit=1)[0]
    return _CoreSpec({
        f'x{i + 1}': 0 if not core.strip() else core.count(',') + 1
        for i, core in enumerate(re.findall(r'\(([^()]*)\)', inputs))
    })


def _immutable_inplace(cls: type) -> type:
    """Make `+=`/`-=`/etc. use pure operators instead of `out=self`."""

    for name in [
        'add', 'sub', 'mul', 'matmul',
        'truediv', 'floordiv', 'mod', 'pow',
        'lshift', 'rshift', 'and_', 'xor', 'or_',
    ]:
        operation = getattr(operator, name)
        method_name = f"__i{name.rstrip('_')}__"
        method = lambda self, other, op=operation: op(self, other)
        method.__name__ = method_name
        setattr(cls, method_name, method)
    return cls


@_immutable_inplace
class Value(np.lib.mixins.NDArrayOperatorsMixin):
    """Contains one value, specifically a [`numpy.ndarray`][numpy.ndarray], per sampled world.

    You should not manually construct `Value` objects. Instead, use
    `unif` to get a fresh `Value` of random numbers, or use math
    and NumPy operations on other `Value`s to get new `Value`s.
    `Value`s with the same number of worlds can be combined even when
    they were generated by separate sampling calls.

    Supports the following operations:

    - Arithmetic operators `+`, `-`, `*`, `/`, `**` (exponentiation),
      `@` (matrix multiplication), etc.

    - Arithmetic assignments, e.g. `+=`. But these are implemented
      with pure functions rather than in-place mutation, i.e. `x += y`
      is essentially just short for `x = x + y`.

    - Most [`numpy.ufunc`][numpy.ufunc]s, though some keyword arguments
      (e.g. `out`) are not supported. The supported [`numpy.ufunc`][numpy.ufunc]
      methods are [`__call__`][numpy.ufunc.__call__],
      [`accumulate`][numpy.ufunc.accumulate], [`outer`][numpy.ufunc.outer], and
      [`reduce`][numpy.ufunc.reduce].

    - Linear-algebra functions require a `Value` as a primary matrix/vector
      argument so NumPy dispatches to this library. Tolerances such as `rtol`
      may then be ordinary arrays or `Value`s as well.

    - The following additional NumPy functions:
      [`numpy.all`][numpy.all],
      [`numpy.any`][numpy.any],
      [`numpy.concatenate`][numpy.concatenate],
      [`numpy.count_nonzero`][numpy.count_nonzero],
      [`numpy.cumulative_prod`][numpy.cumulative_prod],
      [`numpy.cumulative_sum`][numpy.cumulative_sum],
      [`numpy.linalg.cholesky`][numpy.linalg.cholesky],
      [`numpy.linalg.cross`][numpy.linalg.cross],
      [`numpy.linalg.det`][numpy.linalg.det],
      [`numpy.linalg.diagonal`][numpy.linalg.diagonal],
      [`numpy.linalg.eig`][numpy.linalg.eig],
      [`numpy.linalg.eigh`][numpy.linalg.eigh],
      [`numpy.linalg.eigvals`][numpy.linalg.eigvals],
      [`numpy.linalg.eigvalsh`][numpy.linalg.eigvalsh],
      [`numpy.linalg.inv`][numpy.linalg.inv],
      [`numpy.linalg.matmul`][numpy.linalg.matmul],
      [`numpy.linalg.matrix_power`][numpy.linalg.matrix_power],
      [`numpy.linalg.matrix_rank`][numpy.linalg.matrix_rank],
      [`numpy.linalg.matrix_transpose`][numpy.linalg.matrix_transpose],
      [`numpy.linalg.matrix_norm`][numpy.linalg.matrix_norm],
      [`numpy.linalg.pinv`][numpy.linalg.pinv],
      [`numpy.linalg.qr`][numpy.linalg.qr],
      [`numpy.linalg.slogdet`][numpy.linalg.slogdet],
      [`numpy.linalg.svd`][numpy.linalg.svd],
      [`numpy.linalg.svdvals`][numpy.linalg.svdvals],
      [`numpy.linalg.trace`][numpy.linalg.trace],
      [`numpy.linalg.vecdot`][numpy.linalg.vecdot],
      [`numpy.linalg.vector_norm`][numpy.linalg.vector_norm],
      [`numpy.matrix_transpose`][numpy.matrix_transpose],
      [`numpy.max`][numpy.max],
      [`numpy.mean`][numpy.mean],
      [`numpy.min`][numpy.min],
      [`numpy.moveaxis`][numpy.moveaxis],
      [`numpy.permute_dims`][numpy.permute_dims],
      [`numpy.prod`][numpy.prod],
      [`numpy.ptp`][numpy.ptp],
      [`numpy.stack`][numpy.stack],
      [`numpy.std`][numpy.std],
      [`numpy.sum`][numpy.sum],
      [`numpy.swapaxes`][numpy.swapaxes],
      [`numpy.var`][numpy.var],
      and the three-argument form of [`numpy.where`][numpy.where].


    [numpy.all]: https://numpy.org/doc/stable/reference/generated/numpy.all.html#numpy.all
    [numpy.any]: https://numpy.org/doc/stable/reference/generated/numpy.any.html#numpy.any
    [numpy.concatenate]: https://numpy.org/doc/stable/reference/generated/numpy.concatenate.html#numpy.concatenate
    [numpy.count_nonzero]: https://numpy.org/doc/stable/reference/generated/numpy.count_nonzero.html#numpy.count_nonzero
    [numpy.cumulative_prod]: https://numpy.org/doc/stable/reference/generated/numpy.cumulative_prod.html#numpy.cumulative_prod
    [numpy.cumulative_sum]: https://numpy.org/doc/stable/reference/generated/numpy.cumulative_sum.html#numpy.cumulative_sum
    [numpy.linalg.cholesky]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.cholesky.html#numpy.linalg.cholesky
    [numpy.linalg.cross]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.cross.html#numpy.linalg.cross
    [numpy.linalg.det]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.det.html#numpy.linalg.det
    [numpy.linalg.diagonal]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.diagonal.html#numpy.linalg.diagonal
    [numpy.linalg.eig]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.eig.html#numpy.linalg.eig
    [numpy.linalg.eigh]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.eigh.html#numpy.linalg.eigh
    [numpy.linalg.eigvals]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.eigvals.html#numpy.linalg.eigvals
    [numpy.linalg.eigvalsh]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.eigvalsh.html#numpy.linalg.eigvalsh
    [numpy.linalg.inv]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.inv.html#numpy.linalg.inv
    [numpy.linalg.matmul]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.matmul.html#numpy.linalg.matmul
    [numpy.linalg.matrix_power]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.matrix_power.html#numpy.linalg.matrix_power
    [numpy.linalg.matrix_rank]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.matrix_rank.html#numpy.linalg.matrix_rank
    [numpy.linalg.matrix_transpose]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.matrix_transpose.html#numpy.linalg.matrix_transpose
    [numpy.linalg.matrix_norm]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.matrix_norm.html#numpy.linalg.matrix_norm
    [numpy.linalg.pinv]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.pinv.html#numpy.linalg.pinv
    [numpy.linalg.qr]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.qr.html#numpy.linalg.qr
    [numpy.linalg.slogdet]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.slogdet.html#numpy.linalg.slogdet
    [numpy.linalg.svd]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.svd.html#numpy.linalg.svd
    [numpy.linalg.svdvals]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.svdvals.html#numpy.linalg.svdvals
    [numpy.linalg.trace]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.trace.html#numpy.linalg.trace
    [numpy.linalg.vecdot]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.vecdot.html#numpy.linalg.vecdot
    [numpy.linalg.vector_norm]: https://numpy.org/doc/stable/reference/generated/numpy.linalg.vector_norm.html#numpy.linalg.vector_norm
    [numpy.matrix_transpose]: https://numpy.org/doc/stable/reference/generated/numpy.matrix_transpose.html#numpy.matrix_transpose
    [numpy.max]: https://numpy.org/doc/stable/reference/generated/numpy.max.html#numpy.max
    [numpy.mean]: https://numpy.org/doc/stable/reference/generated/numpy.mean.html#numpy.mean
    [numpy.min]: https://numpy.org/doc/stable/reference/generated/numpy.min.html#numpy.min
    [numpy.moveaxis]: https://numpy.org/doc/stable/reference/generated/numpy.moveaxis.html#numpy.moveaxis
    [numpy.ndarray]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.html#numpy.ndarray
    [numpy.permute_dims]: https://numpy.org/doc/stable/reference/generated/numpy.permute_dims.html#numpy.permute_dims
    [numpy.prod]: https://numpy.org/doc/stable/reference/generated/numpy.prod.html#numpy.prod
    [numpy.ptp]: https://numpy.org/doc/stable/reference/generated/numpy.ptp.html#numpy.ptp
    [numpy.stack]: https://numpy.org/doc/stable/reference/generated/numpy.stack.html#numpy.stack
    [numpy.std]: https://numpy.org/doc/stable/reference/generated/numpy.std.html#numpy.std
    [numpy.sum]: https://numpy.org/doc/stable/reference/generated/numpy.sum.html#numpy.sum
    [numpy.swapaxes]: https://numpy.org/doc/stable/reference/generated/numpy.swapaxes.html#numpy.swapaxes
    [numpy.ufunc.__call__]: https://numpy.org/doc/stable/reference/generated/numpy.ufunc.__call__.html#numpy.ufunc.__call__
    [numpy.ufunc.accumulate]: https://numpy.org/doc/stable/reference/generated/numpy.ufunc.accumulate.html#numpy.ufunc.accumulate
    [numpy.ufunc.outer]: https://numpy.org/doc/stable/reference/generated/numpy.ufunc.outer.html#numpy.ufunc.outer
    [numpy.ufunc.reduce]: https://numpy.org/doc/stable/reference/generated/numpy.ufunc.reduce.html#numpy.ufunc.reduce
    [numpy.ufunc]: https://numpy.org/doc/stable/reference/generated/numpy.ufunc.html#numpy.ufunc
    [numpy.var]: https://numpy.org/doc/stable/reference/generated/numpy.var.html#numpy.var
    [numpy.where]: https://numpy.org/doc/stable/reference/generated/numpy.where.html#numpy.where
    """

    _REDUCTIONS = {
        np.all, np.any, np.sum, np.prod, np.min, np.max,
        np.mean, np.var, np.std, np.ptp, np.count_nonzero,
        np.linalg.vector_norm,
    }
    _ACCUMULATIONS = {
        np.cumulative_sum, np.cumulative_prod,
    }
    _AXIS_REARRANGEMENTS = {
        np.permute_dims, np.moveaxis, np.swapaxes,
    }
    _JOINS = {
        np.stack, np.concatenate,
    }
    # Each entry describes array operands' core ranks, an optional shared
    # vector-axis parameter, and whether that axis appears in the output.
    # Worlds become the rightmost batch axis while NumPy evaluates the public
    # function.
    _CORE_FUNCTIONS = {
        np.linalg.cholesky: _CoreSpec({'a': 2}),
        np.linalg.cross: _CoreSpec({'x1': 1, 'x2': 1}, axis='axis', output_axis=True),
        np.linalg.det: _CoreSpec({'a': 2}),
        np.linalg.diagonal: _CoreSpec({'x': 2}),
        np.linalg.eig: _CoreSpec({'a': 2}),
        np.linalg.eigh: _CoreSpec({'a': 2}),
        np.linalg.eigvals: _CoreSpec({'a': 2}),
        np.linalg.eigvalsh: _CoreSpec({'a': 2}),
        np.linalg.inv: _CoreSpec({'a': 2}),
        np.linalg.matmul: _CoreSpec({'x1': 2, 'x2': 2}),
        np.linalg.matrix_norm: _CoreSpec({'x': 2}),
        np.linalg.matrix_power: _CoreSpec({'a': 2}),
        np.linalg.matrix_rank: _CoreSpec({'A': 2, 'tol': 0, 'rtol': 0}),
        np.linalg.matrix_transpose: _CoreSpec({'x': 2}),
        np.linalg.pinv: _CoreSpec({'a': 2, 'rcond': 0, 'rtol': 0}),
        np.linalg.qr: _CoreSpec({'a': 2}),
        np.linalg.slogdet: _CoreSpec({'a': 2}),
        np.linalg.svd: _CoreSpec({'a': 2}),
        np.linalg.svdvals: _CoreSpec({'x': 2}),
        np.linalg.trace: _CoreSpec({'x': 2}),
        np.linalg.vecdot: _CoreSpec({'x1': 1, 'x2': 1}, axis='axis'),
        np.matrix_transpose: _CoreSpec({'x': 2}),
    }
    _SUPPORTED_ARRAY_FUNCTIONS = (
        _REDUCTIONS
        | _ACCUMULATIONS
        | _AXIS_REARRANGEMENTS
        | _JOINS
        | {np.where}
        | _CORE_FUNCTIONS.keys()
    )

    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        raise TypeError("`Value` should not be constructed directly; use `unif`")

    @classmethod
    def _new(cls, values: Any, domain: _Domain) -> Self:
        """Attach trusted world-last sampled storage without interpretation."""

        result = super().__new__(cls)
        array = np.asarray(values)
        if array.ndim == 0 or array.shape[-1] != domain.size:
            raise ValueError("sample storage must match its worlds")
        array.flags.writeable = False
        result._values = array
        result._domain = domain
        result._constant = None
        return result

    @classmethod
    def _from_constant(
        cls, value: Any, domain: _Domain, *, copy: bool = True,
    ) -> Self:
        """Attach a constant, copying external input or sharing trusted storage."""

        constant = np.array(value, copy=True) if copy else np.asarray(value)
        constant.flags.writeable = False
        result = cls._new(_broadcast_worlds(constant, domain.size), domain)
        result._constant = constant
        return result

    @property
    def num_worlds(self) -> int:
        """Number of sampled worlds."""
        return self._values.shape[-1]

    @property
    def shape(self) -> tuple[int, ...]:
        """The [`numpy.ndarray.shape`][numpy.ndarray.shape] of each world's value.


        [numpy.ndarray.shape]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.shape.html#numpy.ndarray.shape
        """
        return self._values.shape[:-1]

    @property
    def samples(self) -> np.ndarray:
        """Samples from all worlds in one big [`numpy.ndarray`][numpy.ndarray].

        `x.samples` has shape `(x.num_worlds, *x.shape)`, i.e.
        `x.samples[i]` is the `i`th world's sample.


        [numpy.ndarray]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.html#numpy.ndarray
        """
        return np.moveaxis(self._values, -1, 0)

    @property
    def size(self) -> int:
        """The [`numpy.ndarray.size`][numpy.ndarray.size] of each world's value.


        [numpy.ndarray.size]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.size.html#numpy.ndarray.size
        """
        return int(np.prod(self.shape))

    @property
    def ndim(self) -> int:
        """The [`numpy.ndarray.ndim`][numpy.ndarray.ndim] of each world's value.


        [numpy.ndarray.ndim]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.ndim.html#numpy.ndarray.ndim
        """
        return len(self.shape)

    @property
    def dtype(self) -> np.dtype:
        """The [`numpy.ndarray.dtype`][numpy.ndarray.dtype] of each world's value.


        [numpy.ndarray.dtype]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.dtype.html#numpy.ndarray.dtype
        """
        return self._values.dtype

    @property
    def mT(self) -> Self:
        """The [`numpy.ndarray.mT`][numpy.ndarray.mT] of each world's value.


        [numpy.ndarray.mT]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.mT.html#numpy.ndarray.mT
        """
        return np.matrix_transpose(self)

    def sample_mean(self) -> np.ndarray:
        """Mean of all worlds' samples.

        Thin wrapper around [`numpy.mean`][numpy.mean]:
        `x.sample_mean()` is `numpy.mean(x.samples, axis=0)`.

        As usual for Python and NumPy, works on Boolean data, too
        (`True` is `1`, `False` is `0`), in which case you can
        interpret the sample mean as an empirical probability.


        [numpy.mean]: https://numpy.org/doc/stable/reference/generated/numpy.mean.html#numpy.mean

        """
        return np.mean(self._values, axis=-1)

    def sample_cov(self) -> np.ndarray:
        """Variance or covariance matrix of all worlds' samples.

        Thin wrapper around [`numpy.cov`][numpy.cov]: `x.sample_cov()`
        is `numpy.cov(x.samples, rowvar=False)`.

        Only works if `x.ndim` is `0`, in which case this outputs a
        scalar variance; or `1`, in which case this outputs a
        covariance matrix.


        [numpy.cov]: https://numpy.org/doc/stable/reference/generated/numpy.cov.html#numpy.cov
        """
        return np.cov(self._values)

    def _values_in(self, domain: _Domain) -> np.ndarray:
        own_domain = self._domain
        if own_domain.same_as(domain):
            return self._values
        if self._constant is not None:
            if not own_domain.is_ancestor_of(domain):
                raise ValueError("sampling values describe incompatible worlds")
            return _broadcast_worlds(self._constant, domain.size)
        return self._values[..., domain.selector_from(own_domain)]

    def _in_domain(self, domain: _Domain) -> Self:
        if self._domain.same_as(domain):
            return self
        result = type(self)._new(self._values_in(domain), domain)
        result._constant = self._constant
        return result

    @staticmethod
    def _common_domain(results: Sequence[Self]) -> _Domain:
        current = Context._CURRENT.get()
        target = current._domain if current is not None else results[0]._domain
        for item in results:
            domain = item._domain
            if domain.is_ancestor_of(target):
                continue
            if current is None and target.is_ancestor_of(domain):
                target = domain
            else:
                raise ValueError("sampling values describe incompatible worlds")
        return target

    @classmethod
    def _apply(cls, inputs: Sequence[Any], operation: Callable[..., Any]) -> Any:
        """Run an array operation in a common domain, then wrap its results.

        Adapters receive world-last arrays and return world-last arrays (or
        trees of them). Constants are evaluated in one synthetic world.
        """

        inputs = [_array_operand(item) for item in inputs]
        results = [item for item in inputs if isinstance(item, Value)]
        domain = cls._common_domain(results)
        constant = all(item._constant is not None for item in results)
        storage_worlds = 1 if constant else domain.size
        arrays = []
        for item in inputs:
            if isinstance(item, Value) and item._constant is None:
                arrays.append(item._values_in(domain))
                continue
            value = item._constant if isinstance(item, Value) else np.asarray(item)
            arrays.append(_broadcast_worlds(value, storage_worlds))

        output = operation(arrays)
        return _map_tree(
            lambda array: (
                cls._from_constant(array[..., 0], domain, copy=False)
                if constant else cls._new(array, domain)
            ),
            output,
        )

    @staticmethod
    def _reject_keywords(kwargs: dict[str, Any], *names: str) -> None:
        rejected = sorted(name for name in names if name in kwargs)
        if rejected:
            joined = ", ".join(f"`{name}=`" for name in rejected)
            raise TypeError(f"`Value` does not support {joined}")

    def __setitem__(self, index: Any, value: Any) -> None:
        raise TypeError("`Value` objects are immutable")

    def __bool__(self) -> bool:
        raise TypeError("a `Value` cannot be converted to `bool`; did you mean to use `procedure`?")

    def __index__(self) -> int:
        raise TypeError("a `Value` cannot be converted to one Python index")

    def __iter__(self):
        if self.ndim == 0:
            raise TypeError("cannot iterate over a scalar `Value`")
        return (self[index] for index in range(self.shape[0]))

    def __len__(self) -> int:
        raise TypeError("`Value` has no Python length; use `.shape[0]` or `.size`")

    def __repr__(self) -> str:
        return f'Value({self._values!r})'

    def __getitem__(self, index: Any) -> Self:
        indices = index if isinstance(index, tuple) else (index,)
        if not all(
            item is None
            or item is Ellipsis
            or isinstance(item, slice)
            or (
                isinstance(item, (int, np.integer))
                and not isinstance(item, (bool, np.bool_))
            )
            for item in indices
        ):
            raise TypeError("`Value` supports only basic indexing")

        return self._apply([self], lambda arrays: arrays[0][indices + (slice(None),)])

    def __array_ufunc__(
        self,
        ufunc: np.ufunc,
        method: str,
        *inputs: Any,
        **kwargs: Any,
    ) -> Any:
        self._reject_keywords(kwargs, 'out', 'where', 'signature', 'extobj')
        if method not in {'__call__', 'reduce', 'accumulate', 'outer'}:
            raise TypeError(f"`Value` does not support ufunc method `{method}`")

        if method == '__call__':
            self._reject_keywords(kwargs, 'axis', 'axes')
            if ufunc.signature is not None:
                return self._delegate_function(
                    ufunc, _signature(ufunc).bind(*inputs, **kwargs),
                    _gufunc_spec(ufunc),
                )

        def operation(arrays: list[np.ndarray]) -> np.ndarray:
            if method == 'reduce':
                kwargs['axis'] = _normalize_axes(
                    kwargs.get('axis', 0), arrays[0].ndim - 1,
                )
            elif method == 'accumulate':
                arrays[0], kwargs['axis'] = _prepare_accumulation(
                    arrays[0], kwargs.get('axis', 0),
                )
            elif method == 'outer':
                left, right = arrays
                arrays = [
                    left.reshape(left.shape[:-1] + (1,) * (right.ndim - 1)
                                 + (left.shape[-1],)),
                    right.reshape((1,) * (left.ndim - 1) + right.shape),
                ]
                return ufunc(*arrays, **kwargs)
            return getattr(ufunc, method)(*arrays, **kwargs)

        return self._apply(inputs, operation)

    def __array_function__(
        self,
        function: Any,
        types: tuple[type, ...],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> Any:
        if function not in self._SUPPORTED_ARRAY_FUNCTIONS:
            name = getattr(function, '__name__', function)
            raise TypeError(f"NumPy function `{name}` is not supported by `Value`")
        if function is np.where:
            if kwargs or len(args) != 3:
                raise TypeError("only `np.where(condition, x, y)` is supported")
            return self._apply(args, lambda arrays: function(*arrays))
        return self._delegate_function(
            function, _signature(function).bind(*args, **kwargs),
            self._CORE_FUNCTIONS.get(function),
        )

    @classmethod
    def _delegate_function(
        cls,
        function: Any,
        bound: inspect.BoundArguments,
        spec: _CoreSpec | None,
    ) -> Any:
        names = (
            [name for name in spec.operands
             if name in bound.arguments and bound.arguments[name] is not None]
            if spec is not None else [next(iter(bound.arguments))]
        )
        joining = function in cls._JOINS
        inputs = (
            tuple(bound.arguments['arrays']) if joining
            else [bound.arguments[name] for name in names]
        )

        def operation(arrays: list[np.ndarray]) -> Any:
            if joining:
                bound.arguments['arrays'] = arrays
            else:
                bound.arguments.update(zip(names, arrays, strict=True))
            if spec is not None:
                return cls._delegate_core_function(function, bound, spec)
            return cls._delegate_axis_function(function, bound)

        return cls._apply(inputs, operation)

    @staticmethod
    def _delegate_core_function(
        function: Any,
        bound: inspect.BoundArguments,
        spec: _CoreSpec,
    ) -> Any:
        squeeze_axes = []
        axis = bound.arguments.get(spec.axis, -1) if spec.axis is not None else None
        batch_shapes = []
        for name, core_ndim in spec.operands.items():
            array = bound.arguments.get(name)
            if array is None:
                continue
            if function in (np.matmul, np.linalg.matmul) and array.ndim == 2:
                promotion_axis = -3 if name == 'x1' else -2
                array = np.expand_dims(array, promotion_axis)
                squeeze_axes.append(promotion_axis)
            if spec.axis is not None:
                if core_ndim != 1:
                    raise AssertionError("axis-aware core operands must be vectors")
                event_axis = _normalize_axis(axis, array.ndim - 1)
                array = np.moveaxis(array, event_axis, -2)
            batch_shapes.append(array.shape[:-(core_ndim + 1)])
            bound.arguments[name] = _expose_core_axes(array, core_ndim)

        if spec.axis is not None:
            bound.arguments[spec.axis] = -1
        world_axis = len(np.broadcast_shapes(*batch_shapes))
        output = function(*bound.args, **bound.kwargs)

        def restore(array: np.ndarray) -> np.ndarray:
            array = np.moveaxis(array, world_axis, -1)
            if squeeze_axes:
                array = np.squeeze(array, axis=tuple(squeeze_axes))
            if spec.output_axis:
                event_axis = _normalize_axis(axis, array.ndim - 1)
                array = np.moveaxis(array, -2, event_axis)
            return array

        return _map_tree(restore, output)

    @classmethod
    def _delegate_axis_function(
        cls,
        function: Any,
        bound: inspect.BoundArguments,
    ) -> Any:
        """Adjust event-axis arguments while leaving the trailing worlds alone."""

        arguments = bound.arguments
        cls._reject_keywords(arguments, 'out', 'where', 'mean')
        value_name = next(iter(arguments))
        value = arguments[value_name]
        array = value[0] if function in cls._JOINS else value
        event_ndim = array.ndim - 1

        if function in cls._REDUCTIONS:
            arguments['axis'] = _normalize_axes(arguments.get('axis'), event_ndim)
        elif function in cls._ACCUMULATIONS:
            axis = arguments.get('axis')
            if axis is None and event_ndim > 1:
                raise ValueError("`axis` is required for multidimensional arrays")
            arguments[value_name], arguments['axis'] = _prepare_accumulation(
                array, axis,
            )
        elif function in cls._JOINS:
            axis = arguments.get('axis', 0)
            if function is np.concatenate and axis is None:
                arguments[value_name] = [_flatten_event_axes(item) for item in value]
                arguments['axis'] = 0
            else:
                arguments['axis'] = _normalize_axis(
                    axis, event_ndim, inserting=function is np.stack,
                )
        elif function is np.permute_dims:
            axes = arguments.get('axes')
            if axes is None:
                axes = tuple(range(event_ndim - 1, -1, -1))
            else:
                axes = tuple(_normalize_axis(axis, event_ndim) for axis in axes)
            arguments['axes'] = axes + (event_ndim,)
        elif function is np.moveaxis:
            for name in ('source', 'destination'):
                arguments[name] = np.lib.array_utils.normalize_axis_tuple(
                    arguments[name], event_ndim,
                )
        elif function is np.swapaxes:
            for name in ('axis1', 'axis2'):
                arguments[name] = _normalize_axis(arguments[name], event_ndim)
        else:
            name = getattr(function, '__name__', function)
            raise AssertionError(f"unhandled axis function `{name}`")

        return function(*bound.args, **bound.kwargs)


# Procedure runtime -----------------------------------------------------------

# A local which has not been defined on every control-flow path.
class _Undefined:
    def __init__(self, name: str) -> None:
        self.name = name

    def raise_error(self) -> None:
        raise ValueError(f"local `{self.name}` was not defined in every active world")


_TREE_TYPES = (tuple, list, dict)


def _tree_kind(tree: Any) -> type | None:
    kind = type(tree)
    if kind in _TREE_TYPES or (
        isinstance(tree, tuple) and hasattr(kind, '_fields')
    ):
        return kind
    return None


def _map_tree(function: Callable[..., Any], *trees: Any) -> Any:
    """Map one tree or zip trees with matching structures."""

    first = trees[0]
    kind = _tree_kind(first)
    if any(_tree_kind(tree) is not kind for tree in trees[1:]):
        raise TypeError("control-flow outputs have different tree structures")
    if kind is None:
        return function(*trees)
    if kind is dict:
        if any(tree.keys() != first.keys() for tree in trees[1:]):
            raise TypeError("control-flow outputs have different tree structures")
        return {
            key: _map_tree(function, *(tree[key] for tree in trees))
            for key in first
        }
    if any(len(tree) != len(first) for tree in trees[1:]):
        raise TypeError("control-flow outputs have different tree structures")
    children = (
        _map_tree(function, *children)
        for children in zip(*trees)
    )
    return kind(*children) if hasattr(kind, '_fields') else kind(children)


def _tree_leaves(tree: Any) -> Iterator[Any]:
    if _tree_kind(tree) is None:
        yield tree
        return
    children = tree.values() if type(tree) is dict else tree
    for child in children:
        yield from _tree_leaves(child)


def _tree_domain(tree: Any) -> _Domain | None:
    values = [leaf for leaf in _tree_leaves(tree) if isinstance(leaf, Value)]
    return None if not values else Value._common_domain(values)


def iter_samples(tree: Any) -> Iterator[Any]:
    """Yield one concrete value tree per sampled world.

    When you have a `tuple` of `Value`s, e.g. `(x, y)`, it's easy to
    get the samples for each coordinate, e.g. `x.samples` and
    `y.samples`. But sometimes you want to iterate through the
    individual samples as `tuple`s. This is the problem `iter_samples`
    solves: `iter_samples((x, y))` yields a sequence of `tuple`s where
    the `i`th `tuple` is `(x.samples[i], y.samples[i])`.

    In addition to `tuple`s, also supports named tuples (including NumPy
    linear-algebra results), `list`s, `dict`s, and nestings thereof.

    Example
    -------
    ```python
    import numpy as np
    import sampling

    @sampling.procedure
    def unit_square_with_extra():
        x = sampling.unif()
        y = sampling.unif()
        extra = {'sum': x + y, 'norm': np.sqrt(x**2 + y**2)}
        return x, y, extra

    xy = unit_square_with_extra(num_worlds=3)

    for x_i, y_i, extra_i in sampling.iter_samples(xy):
        print(f"The norm of ({x_i}, {y_i}) is {extra_i['norm']}")
    ```

    Parameters
    ----------
    `tree` : `object`
        Either a single `Value` or a "tree" of (possibly nested)
        `tuple`s, named tuples, `list`s, and `dict`s whose "leaves" are `Value`s.
        If there are multiple `Value`s, they must all have the same
        number of samples.

    Yields
    ------
    `object`
        The same type of structure as `tree`, but with each `Value`
        replaced by one sample.
    """

    results = [leaf for leaf in _tree_leaves(tree) if isinstance(leaf, Value)]
    if not results:
        raise ValueError("`iter_samples` needs at least one `Value`")
    domain = results[0]._domain
    if any(
        not result._domain.same_as(domain)
        for result in results[1:]
    ):
        raise ValueError("`iter_samples` values must describe the same worlds")

    for index in range(domain.size):
        yield _map_tree(
            lambda leaf: leaf.samples[index] if isinstance(leaf, Value) else leaf,
            tree,
        )


class Context:
    """Set the number of worlds and (optionally) the starting RNG seed.

    Generating new randomness with `unif` requires an active `Context`
    to work. There are two ways to create an active `Context` when one
    is needed:

    - Construct a `Context` as the start of a `with` block, then call
      `Context`-requiring functions in that block.

    - Pass `num_worlds` (and optionally `seed`) to the function. This
      is just a shortcut to the first way that means you don't need to
      write an explicit `with` block.

    Either one of these "sets the current `Context`" for the duration
    of the `with` block or function, respectively, including inner
    function calls.

    Importantly, the current `Context` must be set *exactly once*. As
    a rule of thumb, you should only create a `Context` or pass
    `num_worlds` (and optionally `seed`) at the moment when you
    actually generate the samples. See the example below for some
    specific things that work or don't work.

    One difference between using `Context(num_worlds=n)` in a `with`
    block and simply passing `num_worlds=n` to multiple functions is
    that the `with` block will thread the RNG state through all calls.
    So if you want to call several functions in a row and set one seed
    that makes the whole sequence reproducible, you should use
    `Context`. (Or, alternatively, you can define one outer function
    that calls the whole sequence, and pass `num_worlds=n` to that.)


    [numpy.random.default_rng]: https://numpy.org/doc/stable/reference/random/generator.html#numpy.random.default_rng


    Example
    -------
    ```python
    import numpy as np
    import sampling

    @sampling.procedure
    def twonif():
        # Works: omitting `num_worlds` in inner function calls
        return 2 * sampling.unif()

    # Works: current `Context` is set once by passing in `num_worlds`
    x_0 = sampling.unif(num_worlds=1000)

    # Works: current `Context` is set once by passing in `num_worlds`
    x_1 = twonif(num_worlds=1000)

    with sampling.Context(num_worlds=1000):

        # Works: current `Context` is set once by the `with` statement
        x_2 = sampling.unif()
        x_3 = twonif()

        # Doesn't work: current `Context` is set twice
        try:
            x_4 = sampling.unif(num_worlds=1000)
        except RuntimeError as error:
            print(error)

    # Doesn't work: current `Context` isn't set before calling `unif`
    try:
        x_5 = sampling.unif()
    except RuntimeError as error:
        print(error)

    @sampling.procedure
    def twonif_bad():
        # Doesn't work: passing `num_worlds` in inner function calls...
        return 2 * sampling.unif(num_worlds=1000)

    try:
        # ... because it causes the current `Context` to be set twice
        x_6 = twonif_bad(num_worlds=1000)
    except RuntimeError as error:
        print(error)

    # Doesn't work: the current `Context` isn't set before calling `twonif_bad`
    try:
        x_7 = twonif_bad()
    except RuntimeError as error:
        print(error)
    ```

    Parameters
    ----------
    `num_worlds` : `int`
        Number of worlds to sample. Must be nonnegative.
    `seed` : `object`, optional
        Any RNG seed that's accepted by
        [`numpy.random.default_rng`][numpy.random.default_rng]. In
        particular, it can be a simple `int`, but it can also be a
        whole NumPy RNG object.
    """

    _CURRENT = ContextVar('sampling_context', default=None)

    def __init__(self, *, num_worlds: int, seed: Any = None) -> None:
        if not isinstance(num_worlds, (int, np.integer)):
            raise TypeError("`num_worlds` must be an integer")
        if num_worlds < 0:
            raise ValueError("`num_worlds` must be nonnegative")
        self._domain = _Domain(int(num_worlds))
        self._rng = np.random.default_rng(seed)
        self._token = None

    @classmethod
    def _from_domain(cls, domain: _Domain, rng: Any = None) -> Self:
        context = super().__new__(cls)
        context._domain = domain
        context._rng = rng
        context._token = None
        return context

    @property
    def _num_worlds(self) -> int:
        return self._domain.size

    def _child(self, mask: Any) -> Self:
        domain = self._domain.child(mask)
        if domain is self._domain:
            return self
        return type(self)._from_domain(domain, self._rng)

    def _run(self, function: Callable[[], Any]) -> Any:
        if self._CURRENT.get() is self:
            return self._narrow_tree(function())
        with self:
            return self._narrow_tree(function())

    def __enter__(self) -> Self:
        if self._token is not None:
            raise RuntimeError("a sampling context cannot enter itself twice")
        current = self._CURRENT.get()
        if current is not None:
            if (
                self._domain.parent is None
                or current._rng is not self._rng
                or not current._domain.is_ancestor_of(self._domain)
            ):
                raise RuntimeError(
                    "cannot start a new sampling context inside an active one"
                )
        elif _CONTEXTLESS_PROCEDURE.get() and self._rng is not None:
            raise RuntimeError(
                "cannot start a sampling context inside a contextless procedure"
            )
        self._token = self._CURRENT.set(self)
        return self

    def __exit__(self, *exception: Any) -> None:
        if self._token is None:
            raise RuntimeError("a sampling context is not active")
        self._CURRENT.reset(self._token)
        self._token = None

    def _narrow_tree(self, tree: Any) -> Any:
        return _map_tree(
            lambda value: (
                value._in_domain(self._domain)
                if isinstance(value, Value)
                else value
            ),
            tree,
        )

    def _result(self, value: Any) -> Value | None:
        if value is None:
            return None
        if isinstance(value, _Undefined):
            value.raise_error()
        if isinstance(value, Value):
            return value._in_domain(self._domain)
        return Value._from_constant(value, self._domain)

    def _results(self, tree: Any) -> Any:
        return _map_tree(self._result, tree)

    def _condition_mask(self, value: Any) -> np.ndarray:
        if value is None:
            raise ValueError("a per-world condition cannot be `None`")
        result = self._result(value)
        if result.shape != ():
            raise ValueError(f"condition must be scalar; got shape {result.shape}")
        return np.asarray(result._values, dtype=bool)

    def _merge_trees(self, *domain_trees: tuple[_Domain, Any]) -> Any:
        domains, trees = zip(*domain_trees, strict=True)

        def merge(*leaves: Any) -> Value | None:
            for leaf in leaves:
                if isinstance(leaf, _Undefined):
                    leaf.raise_error()
            if all(leaf is None for leaf in leaves):
                return None
            if any(leaf is None for leaf in leaves):
                raise TypeError("control-flow outputs have incompatible values")

            arrays = [
                leaf._values_in(domain)
                if isinstance(leaf, Value)
                else _broadcast_worlds(leaf, domain.size)
                for domain, leaf in zip(domains, leaves, strict=True)
            ]
            event_shape = np.broadcast_shapes(*(array.shape[:-1] for array in arrays))
            dtype = np.result_type(*(array.dtype for array in arrays))
            merged = np.empty(event_shape + (self._num_worlds,), dtype=dtype)

            for domain, array in zip(domains, arrays, strict=True):
                merged[..., domain.selector_from(self._domain)] = array

            return Value._new(merged, self._domain)

        return _map_tree(merge, *trees)

    @classmethod
    def _current(cls) -> Self:
        current = cls._CURRENT.get()
        if current is None:
            raise RuntimeError("no sampling worlds are active")
        return current

    @classmethod
    def current_num_worlds(cls) -> int:
        """Number of worlds taking the current branch.

        Primarily intended for debugging.

        Example
        -------
        ```python
        import numpy as np
        import sampling

        @sampling.procedure
        def coin_flip_debug():
            if sampling.unif() < 1/2:
                print(f"Flipped heads in {sampling.Context.current_num_worlds()} worlds")
                return 1
            else:
                print(f"Flipped tails in {sampling.Context.current_num_worlds()} worlds")
                return 0

        # Prints the number of worlds that take each branch
        x = coin_flip_debug(num_worlds=1000)

        # Should match the number of worlds where heads was flipped
        print(np.count_nonzero(x.samples))
        ```
        """
        return cls._current()._num_worlds

    @classmethod
    def current_world_indices(cls) -> np.ndarray:
        """Identifiers of the worlds taking the current branch.

        Primarily intended for debugging. Could be slow in cases with many
        worlds or deeply nested control flow (e.g. recursive functions).

        Example
        -------
        ```python
        import numpy as np
        import sampling

        @sampling.procedure
        def coin_flip_debug():
            if sampling.unif() < 1/2:
                print(f"Flipped heads in these worlds: {sampling.Context.current_world_indices()}")
                return 1
            else:
                print(f"Flipped tails in these worlds: {sampling.Context.current_world_indices()}")
                return 0

        # Prints which worlds take which branch
        x = coin_flip_debug(num_worlds=30)

        # Should match the indices of the worlds where heads was flipped
        print(np.nonzero(x.samples)[0])
        ```

        """
        return cls._current()._domain.world_indices()


_CONTEXTLESS_PROCEDURE = ContextVar(
    'sampling_contextless_procedure',
    default=False,
)


def _sampling_entry_point(
    function: Callable[..., Any],
    *,
    allow_without_context: bool = False,
) -> Callable[..., Any]:
    """Allow a sampling callable to start or join a sampling run."""

    signature = inspect.signature(function)
    run_parameters = [
        inspect.Parameter(
            name, inspect.Parameter.KEYWORD_ONLY,
            default=None, annotation=annotation,
        )
        for name, annotation in (('num_worlds', int | None), ('seed', Any))
    ]
    overlaps = [
        parameter.name for parameter in run_parameters
        if parameter.name in signature.parameters
    ]
    if overlaps:
        names = ', '.join(f'`{name}`' for name in overlaps)
        plural = 's' if len(overlaps) != 1 else ''
        raise TypeError(
            f"`{function.__name__}` cannot define reserved sampling "
            f"parameter{plural} {names}"
        )

    parameters = list(signature.parameters.values())
    insertion = len(parameters)
    if parameters and parameters[-1].kind is inspect.Parameter.VAR_KEYWORD:
        insertion -= 1
    parameters[insertion:insertion] = run_parameters

    @functools.wraps(function)
    def entry_point(*args: Any, **kwargs: Any) -> Any:
        if 'num_worlds' not in kwargs:
            if 'seed' in kwargs:
                raise TypeError("`seed` requires `num_worlds`")
            current = Context._CURRENT.get()
            if current is not None:
                if allow_without_context or current._rng is not None:
                    return function(*args, **kwargs)
            elif allow_without_context:
                if _CONTEXTLESS_PROCEDURE.get():
                    return function(*args, **kwargs)
                token = _CONTEXTLESS_PROCEDURE.set(True)
                try:
                    return function(*args, **kwargs)
                finally:
                    _CONTEXTLESS_PROCEDURE.reset(token)
            raise RuntimeError(
                "no sampling run is active; pass `num_worlds=...` to this call"
            )

        if Context._CURRENT.get() is not None or _CONTEXTLESS_PROCEDURE.get():
            raise RuntimeError(
                "`num_worlds` and `seed` may only be passed to the "
                "outermost sampling call"
            )

        with Context(
            num_worlds=kwargs.pop('num_worlds'), seed=kwargs.pop('seed', None),
        ):
            return function(*args, **kwargs)

    entry_point.__signature__ = signature.replace(parameters=parameters)
    return entry_point


@_sampling_entry_point
def unif(shape: int | tuple[int, ...] = ()) -> Value:
    """Sample a "unit uniform" distribution in every world.

    Requires an active `Context` to call. You can have this function
    make its own local `Context` by passing the `num_worlds`
    `int`-valued keyword argument (and optionally the `seed` keyword
    argument). See the `Context` documentation for more details.


    [numpy.ndarray]: https://numpy.org/doc/stable/reference/generated/numpy.ndarray.html#numpy.ndarray


    Example
    -------
    ```python
    import sampling

    xy = sampling.unif(2, num_worlds=1000)

    assert xy.num_worlds == 1000
    assert xy.shape == (2,)
    assert xy.samples.shape == (1000, 2)
    ```

    Parameters
    ----------
    `shape` : `int` or `tuple` of `int`, optional
        Shape of one world's sample, where an `int` is short for a
        one-element `tuple`. Note that this is the shape of each world's
        [`numpy.ndarray`][numpy.ndarray], so it should not include an entry for the
        number of samples.

    Returns
    -------
    `Value`
        Independent uniform samples from the interval [0, 1).
    """

    if isinstance(shape, (int, np.integer)):
        shape = (int(shape),)
    context = Context._current()
    values = context._rng.random(tuple(shape) + (context._num_worlds,))
    return Value._new(values, context._domain)


def if_then_else(
    condition: Any,
    then_body: Callable[[], Any],
    else_body: Callable[[], Any],
) -> Any:
    """In each world, run one of two procedures depending on the condition.

    Note that for the most part, you can write functions with normal
    Python `if`/`elif`/`else` and decorate them with `procedure`. You
    only need `if_then_else` if you're not using `procedure`.

    This function "builds an `if`/`else` statement/expression out of
    parts". The following snippet explains how this works by giving
    the roughly equivalent vanilla Python. The reason `if_then_else`
    is useful is that it allows `condition` to be a `Value`, and
    different worlds can take different branches.

    ```python
    import sampling

    condition = True
    then_body = lambda: 1
    else_body = lambda: 2

    with sampling.Context(num_worlds=1):
        # This line...
        x = sampling.if_then_else(condition, then_body, else_body)

    # ...can be read as...
    if condition:
        y = then_body()
    else:
        y = else_body()

    # ...or as...
    z = then_body() if condition else else_body()

    assert x == y == z == 1
    ```

    The two branches `then_body` and `else_body` can return any type,
    but a `Value` or a `tuple` of `Value`s is typical. The branches
    must return results of the same type, and corresponding `Value`s
    must have the same shape (or NumPy-broadcast-compatible shapes).

    Calling this function with zero active worlds raises `ValueError` without
    running either branch: their output structure cannot be inferred. A run
    started with positive worlds never visits an empty branch naturally.

    Example
    -------
    ```python
    import sampling

    # Number of flips until a weighted coin comes up heads
    @sampling.procedure
    def geometric(p):
        return sampling.if_then_else(
            sampling.unif() < p,       # flip the coin, heads/stop with probability `p`
            lambda: 1,                 # heads: done, so count just this flip
            lambda: 1 + geometric(p),  # tails: not done, so count this flip plus more
        )

    print(geometric(1/3, num_worlds=1000).sample_mean())  # close to 3
    ```

    Parameters
    ----------
    `condition` : `bool` or `Value`
        Condition used to select a branch in each world.
    `then_body` : callable
        Zero-argument function evaluated in worlds where `condition`
        is true. Typically returns either `Value` or `tuple` of
        `Value`s.
    `else_body` : callable
        Zero-argument function evaluated in worlds where `condition`
        is false. Typically returns either `Value` or `tuple` of
        `Value`s.

    Returns
    -------
    `object`, typically `Value` or `tuple` of `Value`s
        Output from all worlds, with different worlds taking different
        branches.
    """

    parent = Context._CURRENT.get()
    inferred = parent is None
    if parent is None:
        if not isinstance(condition, Value):
            return then_body() if condition else else_body()
        parent = Context._from_domain(condition._domain)

    if parent._num_worlds == 0:
        raise ValueError("cannot choose a branch with zero active worlds")
    mask = parent._condition_mask(condition)
    true = parent._child(mask)
    false = parent._child(~mask)

    if true._num_worlds == 0:
        output = false._run(else_body)
    elif false._num_worlds == 0:
        output = true._run(then_body)
    else:
        output = parent._merge_trees(
            (true._domain, true._run(then_body)),
            (false._domain, false._run(else_body)),
        )
    return parent._results(output) if inferred else output


def _and(left: Any, *, right: Callable[[], Any]) -> Any:
    if not isinstance(left, Value):
        return right() if left else left
    return if_then_else(left, right, lambda: left)


def _or(left: Any, *, right: Callable[[], Any]) -> Any:
    if not isinstance(left, Value):
        return left if left else right()
    return if_then_else(left, lambda: left, right)


def _not(value: Any) -> Any:
    if not isinstance(value, Value):
        return not value
    if value.shape != ():
        raise ValueError(f"condition must be scalar; got shape {value.shape}")
    return Value._apply(
        [value], lambda arrays: np.logical_not(np.asarray(arrays[0], dtype=bool)),
    )


def _compare_chain(
    left: Any,
    *steps: tuple[Callable[[Any, Any], Any], Callable[[], Any]],
) -> Any:
    comparison, evaluate_right = steps[0]
    right = evaluate_right()
    output = comparison(left, right)
    if len(steps) == 1:
        return output
    return _and(
        output,
        right=lambda: _compare_chain(right, *steps[1:]),
    )


def while_loop(
    initial_state: Any,
    condition: Callable[[Any], Any],
    loop_body: Callable[[Any], Any],
    *,
    max_iterations: int | None = None,
) -> Any:
    """In each world, iterate a procedure while a condition is true.

    Note that for the most part, you can write functions with normal
    Python `while` loops and decorate them with `procedure`. You only
    need `while_loop` if you're not using `procedure`.

    This function "builds a `while` loop out of parts". In brief: the
    loop has some sort of *state*, each loop iteration updates the
    state, and iteration stops once the state satisfies some
    condition. The following snippet explains how this works by giving
    the roughly equivalent vanilla Python. The reason `while_loop` is
    useful is that it allows `condition` to be a `Value`, and
    different worlds can take different branches.

    ```python
    import sampling

    initial_state = 0
    condition = lambda state: state < 3
    loop_body = lambda state: state + 1

    with sampling.Context(num_worlds=1):
        # This line...
        x = sampling.while_loop(initial_state, condition, loop_body)

    # ...can be read as...
    y = initial_state
    while condition(y):
        y = loop_body(y)

    assert x == y == 3
    ```

    The loop state can in principle have any type, but a `Value` or a
    `tuple` of `Value`s is typical.

    Example
    -------
    ```python
    import sampling

    # Number of flips until a weighted coin comes up heads
    @sampling.procedure
    def geometric(p):
        return sampling.while_loop(
            1,                                   # state is the number of flips so far
            lambda state: sampling.unif() >= p,  # flip the coin, tails/continue with probability `1 - p`
            lambda state: state + 1,             # add one to the state for each flip
        )

    print(geometric(1/3, num_worlds=1000).sample_mean())  # close to 3
    ```

    Parameters
    ----------
    `initial_state` : `object`, typically `Value` or `tuple` of `Value`s
        Initial loop state.
    `condition` : callable
        Function mapping the current loop state to whether or not the
        loop should continue.
    `loop_body` : callable
        Function mapping the current loop state to the next state.
    `max_iterations` : `int`, optional
        Nonnegative maximum number of loop-body updates. An error is raised
        only if another update is requested after this limit is reached.

    Returns
    -------
    `object`, typically `Value` or `tuple` of `Value`s
        Final loop state from all worlds, with different worlds having
        iterated different numbers of times.
    """

    if max_iterations is not None:
        max_iterations = operator.index(max_iterations)
        if max_iterations < 0:
            raise ValueError("`max_iterations` must be nonnegative")

    parent = Context._CURRENT.get()
    inferred = parent is None
    state = initial_state
    iteration = 0
    pending_condition = None

    while parent is None:
        domain = _tree_domain(state)
        if domain is not None:
            parent = Context._from_domain(domain)
            break
        condition_value = condition(state)
        if isinstance(condition_value, Value):
            parent = Context._from_domain(condition_value._domain)
            pending_condition = condition_value
            break
        if not condition_value:
            return state
        if max_iterations is not None and iteration >= max_iterations:
            raise RuntimeError(f"exceeded max_iterations={max_iterations}")
        state = loop_body(state)
        iteration += 1

    active = parent
    state = parent._narrow_tree(state)
    finished: list[tuple[_Domain, Any]] = []

    while active._num_worlds:
        if pending_condition is None:
            mask = active._run(
                lambda: active._condition_mask(condition(state)),
            )
        else:
            mask = active._condition_mask(pending_condition)
            pending_condition = None

        stopped = active._child(~mask)
        if stopped._num_worlds:
            finished.append((
                stopped._domain,
                stopped._narrow_tree(state),
            ))

        continuing = active._child(mask)
        if continuing._num_worlds == 0:
            break
        if max_iterations is not None and iteration >= max_iterations:
            raise RuntimeError(f"exceeded max_iterations={max_iterations}")

        state = continuing._narrow_tree(state)
        update = continuing._run(lambda: loop_body(state))

        _map_tree(lambda *_: None, state, update)
        state = update
        active = continuing
        iteration += 1

    if not finished:
        output = state
    elif len(finished) == 1 and finished[0][0].same_as(parent._domain):
        output = finished[0][1]
    else:
        output = parent._merge_trees(*finished)
    return parent._results(output) if inferred else output


__sampling__ = SimpleNamespace(
    if_then_else=if_then_else,
    while_loop=while_loop,
    _and=_and,
    _or=_or,
    _not=_not,
    _compare_chain=_compare_chain,
    locals=locals,
    _Undefined=_Undefined,
)


# Source rewriting ------------------------------------------------------------

_RESERVED_PREFIX = '__sampling__'
_IF_CONDITION = _RESERVED_PREFIX + 'if_condition'
_IF_BODY_THEN = _RESERVED_PREFIX + 'if_body_then'
_IF_BODY_ELSE = _RESERVED_PREFIX + 'if_body_else'
_WHILE_CONDITION = _RESERVED_PREFIX + 'while_condition'
_WHILE_BODY = _RESERVED_PREFIX + 'while_body'
_WHILE_STATE = _RESERVED_PREFIX + 'while_state'
_COMPILED_FUNCTION = _RESERVED_PREFIX + 'compiled'


class _AssignedNames(ast.NodeVisitor):
    """Collect simple locals assigned in a suite, without entering new scopes."""

    def __init__(self) -> None:
        self.names: dict[str, None] = {}

    def _add(self, name: str) -> None:
        self.names.setdefault(name, None)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            self._add(node.id)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._add(node.name)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return

    visit_ListComp = visit_Lambda
    visit_SetComp = visit_Lambda
    visit_DictComp = visit_Lambda
    visit_GeneratorExp = visit_Lambda

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._add(alias.asname or alias.name.split('.', 1)[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name != '*':
                self._add(alias.asname or alias.name)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self._add(node.name)
        self.generic_visit(node)


def _contains(
    nodes: ast.AST | Iterable[ast.AST],
    *kinds: type[ast.AST],
) -> bool:
    """Search nodes without descending into nested scopes."""

    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)

    def found(node: ast.AST) -> bool:
        return not isinstance(node, scopes) and (
            isinstance(node, kinds)
            or any(found(child) for child in ast.iter_child_nodes(node))
        )

    roots = [nodes] if isinstance(nodes, ast.AST) else nodes
    return any(found(node) for node in roots)


def _assigned_names(statements: list[ast.stmt]) -> list[str]:
    visitor = _AssignedNames()
    for statement in statements:
        visitor.visit(statement)
    return list(visitor.names)


def _arguments(
    names: Sequence[str],
    defaults: Iterable[ast.expr] = (),
) -> ast.arguments:
    return ast.arguments(
        posonlyargs=[],
        args=[ast.arg(arg=name) for name in names],
        vararg=None,
        kwonlyargs=[],
        kw_defaults=[],
        kwarg=None,
        defaults=list(defaults),
    )


def _function_def(
    name: str,
    arguments: list[str],
    body: list[ast.stmt],
    *,
    defaults: Iterable[ast.expr] = (),
) -> ast.FunctionDef:
    return ast.FunctionDef(
        name=name,
        args=_arguments(arguments, defaults),
        body=body,
        decorator_list=[],
        returns=None,
        type_comment=None,
    )


def _ast_name(identifier: str, context: type[ast.expr_context] = ast.Load) -> ast.Name:
    return ast.Name(id=identifier, ctx=context())


def _tuple(
    names: Sequence[str],
    context: type[ast.expr_context] = ast.Load,
) -> ast.Tuple:
    return ast.Tuple(
        elts=[_ast_name(name, context) for name in names],
        ctx=context(),
    )


def _lambda(body: ast.expr, names: Sequence[str] = ()) -> ast.Lambda:
    return ast.Lambda(args=_arguments(names), body=body)


def _call(function: ast.expr, *args: ast.expr, **kwargs: ast.expr) -> ast.Call:
    return ast.Call(
        func=function,
        args=list(args),
        keywords=[
            ast.keyword(arg=name, value=value) for name, value in kwargs.items()
        ],
    )


class _ControlFlowTransformer(ast.NodeTransformer):
    @staticmethod
    def _runtime(name: str) -> ast.Attribute:
        return ast.Attribute(
            value=_ast_name(_RESERVED_PREFIX),
            attr=name,
            ctx=ast.Load(),
        )

    def _error(self, node: ast.AST, message: str) -> SyntaxError:
        error = SyntaxError(message)
        error.lineno = getattr(node, 'lineno', None)
        error.offset = getattr(node, 'col_offset', 0) + 1
        return error

    def _suite(self, statements: list[ast.stmt]) -> list[ast.stmt]:
        module = ast.Module(body=statements, type_ignores=[])
        return self.generic_visit(module).body

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.expr:
        if _contains(node.values[1:], ast.NamedExpr):
            raise self._error(node, "assignment in a lazy Boolean operand")
        helper = '_and' if isinstance(node.op, ast.And) else '_or'

        output = self.visit(node.values[-1])
        for operand in reversed(node.values[:-1]):
            left = self.visit(operand)
            output = _call(self._runtime(helper), left, right=_lambda(output))
        return ast.copy_location(output, node)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.expr:
        if not isinstance(node.op, ast.Not):
            return self.generic_visit(node)
        operand = self.visit(node.operand)
        call = _call(self._runtime('_not'), operand)
        return ast.copy_location(call, node)

    def visit_Compare(self, node: ast.Compare) -> ast.expr:
        if len(node.ops) == 1:
            return self.generic_visit(node)
        if _contains(node.comparators, ast.NamedExpr):
            raise self._error(node, "assignment in a lazy comparison operand")

        left = self.visit(node.left)
        steps: list[ast.expr] = []
        for operator, comparator in zip(node.ops, node.comparators, strict=True):
            right = self.visit(comparator)
            steps.append(
                ast.Tuple(
                    elts=[
                        _lambda(
                            ast.Compare(
                                left=_ast_name('left'),
                                ops=[operator],
                                comparators=[_ast_name('right')],
                            ),
                            ['left', 'right'],
                        ),
                        _lambda(right),
                    ],
                    ctx=ast.Load(),
                )
            )
        call = _call(self._runtime('_compare_chain'), left, *steps)
        return ast.copy_location(call, node)

    def visit_IfExp(self, node: ast.IfExp) -> ast.expr:
        if _contains((node.body, node.orelse), ast.NamedExpr):
            raise self._error(node, "assignment in a lazy conditional operand")
        condition = self.visit(node.test)
        then_value = self.visit(node.body)
        otherwise_value = self.visit(node.orelse)
        call = _call(
            self._runtime('if_then_else'),
            condition,
            _lambda(then_value),
            _lambda(otherwise_value),
        )
        return ast.copy_location(call, node)

    def _local_value(self, name: str) -> ast.expr:
        namespace = _call(self._runtime('locals'))
        return _call(
            ast.Attribute(value=namespace, attr='get', ctx=ast.Load()),
            ast.Constant(value=name),
            _call(self._runtime('_Undefined'), ast.Constant(value=name)),
        )

    @staticmethod
    def _suite_guaranteed_return(statements: list[ast.stmt]) -> bool:
        if not statements:
            return False
        final = statements[-1]
        return isinstance(final, ast.Return) or (
            isinstance(final, ast.If)
            and all(
                _ControlFlowTransformer._suite_guaranteed_return(body)
                for body in (final.body, final.orelse)
            )
        )

    def visit_If(self, node: ast.If) -> ast.stmt | list[ast.stmt]:
        bodies = [node.body, node.orelse]
        all_return = all(
            self._suite_guaranteed_return(body) for body in bodies
        )
        has_return = _contains([*node.body, *node.orelse], ast.Return)
        if has_return and not all_return:
            raise self._error(node, "cannot mix returning and continuing `if` paths")

        state = _assigned_names([*node.body, *node.orelse])

        helpers = []
        for name, body in zip((_IF_BODY_THEN, _IF_BODY_ELSE), bodies, strict=True):
            transformed_body = self._suite(body)
            if not all_return:
                transformed_body.append(ast.Return(value=_tuple(state)))
            helper = _function_def(
                name,
                state,
                transformed_body,
                defaults=[self._local_value(state_name) for state_name in state],
            )
            helpers.append(ast.copy_location(helper, node))

        # Evaluate the test before helper defaults capture incoming locals.
        condition = ast.Assign(
            targets=[_ast_name(_IF_CONDITION, ast.Store)],
            value=self.visit(node.test),
        )
        call = _call(
            self._runtime('if_then_else'),
            _ast_name(_IF_CONDITION),
            _ast_name(_IF_BODY_THEN),
            _ast_name(_IF_BODY_ELSE),
        )
        ast.copy_location(call, node)
        if all_return:
            result: ast.stmt = ast.Return(value=call)
        else:
            result = ast.Assign(targets=[_tuple(state, ast.Store)], value=call)
        return [
            ast.copy_location(condition, node.test),
            *helpers,
            ast.copy_location(result, node),
        ]

    def visit_While(self, node: ast.While) -> ast.stmt | list[ast.stmt]:
        if node.orelse:
            raise self._error(node, "cannot rewrite `while ... else`")
        if _contains(node.body, ast.Break, ast.Continue, ast.Return):
            raise self._error(node, "unsupported control flow in `while` body")
        if _contains(node.test, ast.NamedExpr):
            raise self._error(node, "assignment in `while` condition")

        state = _assigned_names(node.body)
        unpack_state = ast.Assign(
            targets=[_tuple(state, ast.Store)],
            value=_ast_name(_WHILE_STATE),
        )

        condition = _function_def(
            _WHILE_CONDITION,
            [_WHILE_STATE],
            [unpack_state, ast.Return(value=self.visit(node.test))],
        )
        body = _function_def(
            _WHILE_BODY,
            [_WHILE_STATE],
            [
                unpack_state,
                *self._suite(node.body),
                ast.Return(value=_tuple(state)),
            ],
        )
        ast.copy_location(condition, node)
        ast.copy_location(body, node)

        call = _call(
            self._runtime('while_loop'),
            ast.Tuple(
                elts=[self._local_value(name) for name in state],
                ctx=ast.Load(),
            ),
            _ast_name(_WHILE_CONDITION),
            _ast_name(_WHILE_BODY),
        )
        result = ast.Assign(targets=[_tuple(state, ast.Store)], value=call)
        return [condition, body, ast.copy_location(result, node)]


def _check_rewrite_structure(function: ast.FunctionDef) -> None:
    for node in ast.walk(function):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            raise SyntaxError("sampling procedures cannot use `global` or `nonlocal`")
        for field in ('id', 'arg', 'attr', 'name', 'asname'):
            value = getattr(node, field, None)
            if isinstance(value, str) and any(
                part.startswith(_RESERVED_PREFIX) for part in value.split('.')
            ):
                raise SyntaxError(f"reserved name prefix: {_RESERVED_PREFIX}")


def _rewrite(
    source: str,
    function_name: str | None = None,
    *,
    filename: str = '<sampling>',
    first_lineno: int = 1,
) -> tuple[ast.FunctionDef, str]:
    parsed = ast.parse(textwrap.dedent(source), filename=filename)
    ast.increment_lineno(parsed, first_lineno - 1)

    functions = [
        node
        for node in parsed.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and (function_name is None or node.name == function_name)
    ]
    if len(functions) != 1:
        raise SyntaxError("expected exactly one matching top-level function")
    function = functions[0]
    if isinstance(function, ast.AsyncFunctionDef):
        raise SyntaxError("cannot rewrite an async sampling procedure")

    _check_rewrite_structure(function)
    # Re-executing the transformed definition must not reapply its decorators.
    function.decorator_list = []
    function.body = _ControlFlowTransformer()._suite(function.body)
    ast.fix_missing_locations(parsed)
    return function, ast.unparse(parsed)


def _code_named(code: CodeType, name: str) -> CodeType:
    return next(
        constant
        for constant in code.co_consts
        if isinstance(constant, CodeType) and constant.co_name == name
    )


def _compile_function(
    function: FunctionType,
    transformed_function: ast.FunctionDef,
) -> FunctionType:
    freevars = function.__code__.co_freevars
    wrapper_name = '__sampling__compile'
    transformed_function.name = _COMPILED_FUNCTION
    wrapper = _function_def(
        wrapper_name,
        [*freevars, _RESERVED_PREFIX],
        [transformed_function],
    )
    module = ast.Module(body=[wrapper], type_ignores=[])
    ast.fix_missing_locations(module)
    filename = inspect.getsourcefile(function) or '<sampling>'
    module_code = compile(module, filename, 'exec')
    function_code = _code_named(
        _code_named(module_code, wrapper_name),
        _COMPILED_FUNCTION,
    ).replace(
        co_name=function.__code__.co_name,
        co_qualname=function.__code__.co_qualname,
    )

    cells = dict(zip(freevars, function.__closure__ or (), strict=True))
    cells[_RESERVED_PREFIX] = CellType(__sampling__)
    closure = tuple(cells[name] for name in function_code.co_freevars)
    rewritten = FunctionType(
        function_code,
        function.__globals__,
        function.__name__,
        function.__defaults__,
        closure or None,
    )
    rewritten.__kwdefaults__ = function.__kwdefaults__
    return rewritten


def procedure(func: FunctionType) -> FunctionType:
    """Rewrite a function's Python control flow to work with `Value`s.

    Replaces `if`/`elif`/`else`s with `if_then_else`s, and replaces
    `while`s with `while_loop`s. This means different worlds can take
    different paths through the control flow. Also handles the control
    flow (namely short-circuiting) of `and`, `or`, and comparison
    chains, e.g. `x < y < expensive()` doesn't evaluate `expensive()`
    in worlds where `x >= y`.

    Intended to be used as a decorator on an ordinary function defined
    with `def`. Does not work on arbitrary callables, e.g. passing in
    a `lambda` is not supported.

    The rewritten function requires an active `Context` if it ever
    generates randomness using `unif`. You can have it make its own
    local `Context` by passing the `num_worlds` `int`-valued keyword
    argument (and optionally the `seed` keyword argument), as in the
    example below. See the `Context` documentation for more details.

    (If the function doesn't call `unif`, then no active `Context` is
    needed. Using `procedure` on a non-random function can be useful
    for its other features, such as rewriting boolean operations to
    work on `Value`s. In this case, you can call the function without
    passing `num_worlds` or `seed`.)

    Example
    -------
    ```python
    import sampling

    # Consider the following contrived game. We flip a fair coin until
    # we get heads, then flip that many coins again. We "win" if all
    # of the coins in the second round are heads. The following
    # function faithfully (but perhaps a bit too fancily) simulates
    # this game.
    @sampling.procedure
    def win_contrived_game():
        heads_first_round = sampling.unif() < 1/2
        heads_second_round = sampling.unif() < 1/2
        return heads_second_round and (heads_first_round or win_contrived_game())

    print(win_contrived_game(num_worlds=1000).sample_mean())  # fraction of times won
    ```

    Parameters
    ----------
    `func` : function
        Function to rewrite. Needs to be a standard function defined
        with `def`.

    Returns
    -------
    function
        Rewritten function where control flow can happen differently
        in different worlds.

    Notes
    -----
    Does not support some constructs, e.g. `break`/`continue` in
    `while`, `global`/`nonlocal`, and using `return` in some but not
    all branches of an `if`/`elif`/`else`.

    When branches continue afterward, every local assigned in either branch
    must be defined in all active worlds, even if it is only a temporary.
    Initialize such locals before the `if`, or assign them in both branches.
    This restriction does not apply when every branch returns its output.

    Leaves other control flow constructs, such as `for` loops,
    untouched. This means that though you can still use `for` loops,
    the loop will execute the same way in each world.

    Mutation, printing, and other side effects are allowed but are
    *highly discouraged*. This is because these side effects in a
    given branch happen once per time Python visits that branch, which
    does not neatly correspond to the number of times any particular
    world visits that branch. That said, side effects are sometimes
    useful for debugging purposes, as shown in the examples for
    `Context.current_num_worlds` and `Context.current_world_indices`.
    """

    if any(check(func) for check in (
        inspect.isgeneratorfunction,
        inspect.isasyncgenfunction,
        inspect.iscoroutinefunction,
    )):
        raise SyntaxError("sampling procedures cannot be generators or async functions")

    try:
        source_lines, first_lineno = inspect.getsourcelines(func)
    except (OSError, TypeError) as error:
        raise SyntaxError(f"could not recover source for {func!r}") from error
    filename = inspect.getsourcefile(func) or '<sampling>'
    try:
        transformed_function, transformed_source = _rewrite(
            ''.join(source_lines), func.__name__,
            filename=filename, first_lineno=first_lineno,
        )
    except SyntaxError as error:
        error.filename = filename
        raise
    rewritten = _compile_function(func, transformed_function)

    @functools.wraps(func)
    def finalized(*args: Any, **kwargs: Any) -> Any:
        current = Context._CURRENT.get()
        if current is not None:
            return current._results(rewritten(*args, **kwargs))

        domain = _tree_domain((args, kwargs))
        if domain is None:
            return rewritten(*args, **kwargs)

        with Context._from_domain(domain) as inferred:
            return inferred._results(rewritten(*args, **kwargs))

    finalized.transformed_source = transformed_source
    return _sampling_entry_point(finalized, allow_without_context=True)
