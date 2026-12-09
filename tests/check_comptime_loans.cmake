reject([[const BAD = comptime { var n = 1; let r = &n; n = 2; *r };]] "comptime storage is borrowed")
reject([[const BAD = comptime { var n = 1; let r = &mut n; let old = n; *r + old };]] "comptime storage is borrowed")
reject([[const BAD = comptime { var n = 1; let aliases = (&mut n, &n); 0 };]] "conflicting temporary comptime borrow")
reject([[fn read(a:&mut i32,b:&i32)->i32 { return *b; }
const BAD = comptime { var n = 1; read(&mut n, &n) };]] "conflicting temporary comptime borrow")
reject([[fn set(a:&mut i32,b:&mut i32)->void { *a=1; *b=2; }
const BAD = comptime { var n = 1; let r = &mut n; set(r,r); n };]] "conflicting temporary comptime borrow")
reject([[const BAD = comptime { let n = 1; let pair = (&n, 2); pair };]] "outlives borrowed storage")
reject([[const BAD = comptime { let outer = 1; var p = &outer; { let inner = 2; p = &inner; } *p };]] "outlives borrowed storage")
reject([[const BAD = comptime { var n = 1; let p = &mut n; let q = p; *p };]] "use of moved comptime value")
reject([[fn forward(x:&mut i32)->&mut i32 {return x;}
const BAD = comptime { var n = 1; let p = &mut n; let q = forward(p); *p };]] "use of moved comptime value")
reject([[const BAD = comptime { var xs=[1,2]; for x in &mut xs { xs[1]=3; } xs[1] };]] "comptime iteration borrows this storage")

reject([[struct Entry { n:i32 } impl Entry { fn drop(&mut self)->void {} }
const BAD=comptime { let old=Entry{n:2}; let moved=own old; let p=&old; 0 };]] "moved")
reject([[@[repr(C)] @[packed] struct Packed { c:u8, n:i32 }
const BAD=comptime { let p=Packed{ c:0u8, n:1 }; let view=&p.n; *view };]] "unaligned packed field")
reject([[struct Item { n:i32 }
const BAD = comptime { var item=Item { n:1 }; let p=&mut item; let moved=p; let bad=&p.n; *bad };]] "use of moved comptime value")
reject([[struct Watch<'a> { item:&'a i32 } impl Watch { fn drop(&mut self)->void { let p=self.item; let n=*p; } }
const BAD=comptime { let first=1; var watcher=Watch { item:&first }; let later=2; watcher.item=&later; 42 };]] "comptime destructor outlives borrowed storage")
reject([[struct Pair { n:i32 } fn touch(p:&mut Pair)->void { p.n=1; }
const BAD=comptime { var pair=Pair { n:0 }; let parent=&mut pair; let field=&parent.n; touch(parent); *field };]] "comptime storage is borrowed")
