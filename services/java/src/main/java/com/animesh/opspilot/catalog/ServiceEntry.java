// Author: Animesh Kumar Dubey
package com.animesh.opspilot.catalog;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.time.Instant;
import java.util.List;

/** One service of a company: who owns it, how important it is and what it calls. */
public record ServiceEntry(String name, String team, int tier, String language, List<String> dependsOn, long revision,
        boolean edited, String updatedBy, Instant updatedAt) {
    static final String NAME = "[A-Za-z0-9][A-Za-z0-9._-]{0,78}";

    /** What a delivery pipeline says about a service. */
    public record Registration(@NotNull @Pattern(regexp = NAME) String name, @NotBlank @Size(max = 80) String team,
            @Min(1) @Max(4) int tier, @Size(max = 40) String language,
            @NotNull @Size(max = 100) List<@NotNull @Pattern(regexp = NAME) String> dependsOn) {
    }

    /** What a person may change. */
    public record Edit(@NotBlank @Size(max = 80) String team, @Min(1) @Max(4) int tier,
            @NotNull @Size(max = 100) List<@NotNull @Pattern(regexp = NAME) String> dependsOn) {
    }

    boolean says(Registration given) {
        return team.equals(given.team()) && tier == given.tier() && java.util.Objects.equals(language, given.language())
                && dependsOn.equals(given.dependsOn());
    }
}
