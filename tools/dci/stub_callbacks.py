"""Render Vyx dispatch for the methods selected by a producer Stub backend."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CallbackMethod:
    name: str
    parameters: tuple[str, ...]
    result: str
    mutable: bool

    @property
    def field(self):
        return "on_" + self.name

    @property
    def callback_type(self):
        return f"cfn({', '.join(('rawptr', *self.parameters))}) -> {self.result}"

    @property
    def formals(self):
        return [f"a{i}: {ty}" for i, ty in enumerate(self.parameters)]

    @property
    def actuals(self):
        return [f"a{i}" for i in range(len(self.parameters))]

    def member(self):
        receiver = "&mut self" if self.mutable else "&self"
        return f"    fn {self.name}({', '.join([receiver, *self.formals])}) -> {self.result};"

    def thunk(self, prefix, trait):
        signature = ", ".join(["context: rawptr", *self.formals])
        receiver = "&mut T" if self.mutable else "&T"
        borrow = "ptr_borrow_mut(address, &mut address)" if self.mutable else "ptr_borrow(address, &address)"
        action = "return " if self.result != "void" else ""
        return f"""fn {prefix}_{self.field}<T>({signature}) -> {self.result} where T: {trait} {{
    var address = context as *T;
    let state: {receiver} = {borrow};
    {action}state.{self.name}({', '.join(self.actuals)});
}}"""

    def entry(self, prefix):
        return f"{prefix}_{self.field}::<T>"


def callback_trait(name, methods, prefix):
    return [f"pub trait {name} {{", *(m.member() for m in methods), "}",
            *(m.thunk(prefix, name) for m in methods)]
