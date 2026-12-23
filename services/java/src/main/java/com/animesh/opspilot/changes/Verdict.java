// Author: Animesh Kumar Dubey
package com.animesh.opspilot.changes;

/** How a step of a change went. */
public record Verdict(Way way, String detail) {
    public enum Way {
        GO,
        /** The other side answered, and it is a no. */
        NO,
        /** No answer. */
        AWAY
    }

    static Verdict go(String detail) {
        return new Verdict(Way.GO, detail);
    }

    static Verdict no(String detail) {
        return new Verdict(Way.NO, detail);
    }

    static Verdict away(String detail) {
        return new Verdict(Way.AWAY, detail);
    }

    boolean isGo() {
        return way == Way.GO;
    }
}
