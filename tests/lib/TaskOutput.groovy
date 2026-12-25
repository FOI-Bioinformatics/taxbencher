// Shared by the module tests of failing tasks
class TaskOutput {

    // What the failed task wrote to stderr, as reported by Nextflow. The report also contains the task
    // script, in which the error messages occur as well, so the whole output is no evidence of the reason.
    static String commandError(List stdout, List stderr) {
        def parts = (stdout + stderr).join('\n').split('Command error:', 2)
        return parts.size() == 2 ? parts[1].split('Work dir:', 2)[0] : ''
    }
}
