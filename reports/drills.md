# Failure drills

| Drill | Check | Result |
|---|---|---|
| migration_fails | old_version_still_served | pass |
| migration_fails | recovers_after_fix | pass |
| migration_fails | status_failed | pass |
| migration_fails | update_exit_nonzero | pass |
| app_crash | healthy_again | pass |
| app_crash | restart_count_increased | pass |
| parallel_up | both_exit_zero | pass |
| parallel_up | both_healthy | pass |
| parallel_up | both_listed | pass |
| parallel_up | separate_data | pass |
| down_twice | all_resources_gone | pass |
| down_twice | second_exit_zero | pass |
| ttl_gc | expired_removed | pass |
| ttl_gc | fresh_kept | pass |
| foreign_name_refused | decoy_untouched_by_gc | pass |
| foreign_name_refused | destroy_refused | pass |
| quota_refused | no_container_created | pass |
| quota_refused | sixth_refused | pass |
